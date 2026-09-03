# =============================================================================
# broker_connection.py — Camada única de conexão/reconexão com a corretora
# =============================================================================
# Substitui os 4 sistemas sobrepostos e descoordenados que existiam antes
# dentro de iq_bot_engine.py:
#   - ensure_connection()               (loop de backoff próprio, duplicado)
#   - _force_reconnect() / _force_reconnect_impl()
#   - _ws_begin_quarantine() / _ws_start_recovery()
#   - os ~9 pontos espalhados pelo arquivo que chamavam esses métodos direto
#     (watchdogs de loop congelado, burst de timeout de candles, recuperação
#     de ordem pendente, etc.)
#
# NÃO substitui nem remove os monkeypatches _patch_iqoptionapi_*/
# _patch_exnovaapi_* que continuam no topo de iq_bot_engine.py — aqueles
# corrigem busy-waits sem timeout DENTRO da biblioteca de terceiros
# (iqoptionapi/exnovaapi) e são um problema ortogonal a este módulo. Este
# módulo assume que essas chamadas já têm timeout real e cuida apenas da
# orquestração de "quando reconectar e como decidir se a reconexão deu certo
# de verdade".
#
# -----------------------------------------------------------------------------
# BUG RAIZ QUE ESTE MÓDULO CORRIGE (visto nos logs de produção enviados):
#
#   ✅ WebSocket reconectado! (Total reconexões: N)
#   ...
#   ⚠️ WS Degradado: 4 ciclos seguidos com get_candles() vazio
#   🧯 WS em quarentena...
#   ❌ Reconexão forçada falhou: Timeout ao conectar (sem resposta em 28s)
#
# O código antigo declarava "reconectado" assim que connect() + change_balance()
# retornavam OK — sem NUNCA confirmar que o streaming de dados (get_candles)
# realmente voltou a responder. Resultado: o socket reconectava, mas os dados
# não voltavam a fluir, e o próximo ciclo de scan já estourava timeout de novo,
# reentrando em quarentena — um loop que nunca resolvia a causa.
#
# Correção aqui: toda reconexão passa por um passo de VERIFICAÇÃO (busca real
# de candles de um ativo líquido conhecido) antes de a conexão ser declarada
# CONNECTED e a quarentena ser liberada. Se a verificação falhar, conta como
# FALHA de reconexão (entra no backoff/streak), não como sucesso seguido de
# degradação.
# =============================================================================

import threading
import time


class ConnState:
    """Estados possíveis — fonte única de verdade sobre a conexão."""
    DISCONNECTED = "DISCONNECTED"     # nunca conectou ou API não existe
    CONNECTED = "CONNECTED"           # conectado E streaming confirmado
    RECONNECTING = "RECONNECTING"     # reconexão em andamento (lock ocupado)
    QUARANTINED = "QUARANTINED"       # declarado instável — scan reduzido
    PAUSED = "PAUSED"                 # falhas demais seguidas — robô pausado


class ConnectionManager:
    """
    Dona única do ciclo de vida da conexão com a corretora.

    Recebe uma referência ao `engine` (BotEngine) apenas para:
      - ler running_config (email/senha/broker/account_type)
      - chamar _log/_status/send_telegram/_has_internet/_loop_active_sleep
        (reaproveita o que já existia e funciona bem no engine)
      - espelhar o estado em atributos do engine (self.engine.reconnect_count,
        self.engine._ws_hard_quarantine_until, etc.) para não quebrar as
        ~90 leituras desses atributos espalhadas pelo resto do arquivo
        (scan loop, dashboard, watchdogs de UI). Isso é feito de propósito
        em vez de forçar reescrever todos os call-sites de uma vez só — a
        fonte de verdade passa a ser este objeto, o engine só reflete.

    Todas as chamadas potencialmente bloqueantes da corretora passam por
    `_safe_call()`, que roda a chamada numa thread auxiliar com timeout real
    e nunca deixa o chamador pendurado — igual ao padrão que já existia no
    engine (_api_call_with_timeout), reimplementado aqui para o módulo ficar
    autocontido e testável fora do BotEngine.
    """

    # ── Tuning (equivalente ao que já existia, só centralizado aqui) ─────────
    RECONNECT_LOCK_TIMEOUT = 25.0
    RECONNECT_DEDUP_WINDOW = 3.0          # reaproveita resultado de reconexão < 3s atrás
    CONNECT_TIMEOUT = 32.0                # orçamento p/ connect() (lib usa até 28s internos)
    CHANGE_BALANCE_TIMEOUT = 5.0
    VERIFY_TIMEOUT = 10.0                 # orçamento p/ confirmar que dados voltaram a fluir
    CANDLE_BURST_THRESHOLD = 8            # timeouts de candle seguidos -> força recovery
    RECOVERY_COOLDOWN_BASE = 45.0
    RECOVERY_COOLDOWN_CAP = 300.0
    AUTO_PAUSE_AFTER = 3                  # falhas de reconexão seguidas -> pausa robô
    EARLY_WARNING_AT = 2                  # falhas seguidas -> avisa Telegram (antes de pausar)
    ENSURE_MAX_ATTEMPTS = 15
    ENSURE_BACKOFF_CAP = 60.0
    QUARANTINE_MIN_SECS = 5.0
    DEGRADE_STREAK_RESET_AFTER = 600.0    # >10min desde última quarentena = evento novo
    DEGRADE_POOL_FLOOR = 8
    DEGRADE_POOL_STEP = 7
    DEGRADE_STAGGER_STEP = 0.2
    DEGRADE_STAGGER_CAP = 0.6
    DEGRADE_WINDOW_BASE = 360.0
    DEGRADE_WINDOW_STEP = 300.0
    DEGRADE_WINDOW_CAP = 1200.0
    # FIX GET-ALL-PROFIT-CIRCUIT-BREAKER: get_all_profit() era chamado por 4
    # call sites independentes no engine (atualização de ativos, Masaniello
    # Guard, HYDRA V2 Backtest, check_realtime_payout), cada um com seu
    # próprio timeout/cache, sem nada em comum. Quando o endpoint fica doente
    # do lado da corretora (throttling), os 4 continuam martelando ele em
    # paralelo — o que só prolonga/agrava o problema — e cada falha em
    # qualquer um deles ainda contava como evento de quarentena novo,
    # alimentando o degrade_streak sem parar. Agora existe um único fetcher
    # (get_all_profit_shared) com: single-flight (nunca 2 chamadas
    # concorrentes), cache curto para uso normal, e um circuit breaker que
    # espaça as tentativas quando o endpoint está falhando repetidamente.
    PROFIT_CACHE_TTL = 60.0               # reaproveita resultado bom por 60s (era 20s — reduzia chamadas desnecessárias ao endpoint)
    PROFIT_FETCH_TIMEOUT = 15.0           # timeout por tentativa individual
    PROFIT_BREAKER_TRIP_AFTER = 3         # falhas seguidas -> abre o circuito
    PROFIT_BREAKER_COOLDOWN_BASE = 60.0   # 1ª pausa do circuito aberto
    # FIX THROTTLE-RECOVERY: o teto original de 180s era insuficiente — nos
    # logs de produção o throttling durava 5-10min (300-600s), mas o circuit
    # breaker reabre e tenta de novo em 180s, falha de novo, e o ciclo continua
    # sem nunca deixar o endpoint recuperar. Aumentado para 300s (5min) para
    # alinhar com o tempo real de recuperação observado nos logs.
    PROFIT_BREAKER_COOLDOWN_CAP = 300.0   # teto da pausa (com backoff) — era 180s
    # FIX DEGRADE-STREAK-SO-RESETA-POR-SUCESSO: antes o streak só zerava após
    # 10min sem NENHUMA quarentena nova — mas se as quarentenas se repetem a
    # cada 4-5min (throttling real), o streak nunca reseta e o pool fica
    # travado no piso pra sempre. Agora, além do reset por tempo parado,
    # também reseta o streak quando há N sinais reais de recuperação
    # (get_all_profit respondendo OU candles fluindo para mais de 1 ativo)
    # em sequência — sinal de que o streaming voltou de verdade, não só que
    # ficamos quietos por tempo suficiente.
    DEGRADE_STREAK_RESET_SUCCESSES = 3

    def __init__(self, engine, create_adapter_fn, verify_asset: str = "EURUSD"):
        self.engine = engine
        self._create_adapter = create_adapter_fn
        self._verify_asset = verify_asset

        self._lock = threading.RLock()
        self._reconnect_lock = threading.Lock()

        self.state = ConnState.DISCONNECTED
        self.api = None

        # Contadores/streaks — espelhados no engine via _sync()
        self.reconnect_count = 0
        self.consecutive_candle_timeouts = 0
        self.candle_timeout_burst = 0
        self.reconnect_fail_streak = 0
        self.last_event_ts = 0.0
        self.net_was_down = False
        self.zombie_threads = 0

        self.quarantine_until = 0.0
        self.zombie_pause_until = 0.0
        self.last_quarantine_ts = 0.0
        self.quarantine_last_log_ts = 0.0

        self.recovery_in_progress = False
        self.last_recovery_ts = 0.0
        self.streak_start_ts = 0.0
        self.auto_pause_notified = False
        self.early_warning_sent = False

        self.degrade_streak = 0
        self.degrade_pool_size = 0
        self.degrade_stagger = 0.0
        self.degrade_pool_until = 0.0
        self.degrade_recovery_successes = 0  # sucessos reais seguidos p/ resetar streak

        self.candle_cache = {}

        # ── Estado do fetcher compartilhado de get_all_profit() ──────────
        self._profit_lock = threading.Lock()
        self._profit_fetch_in_progress = False
        self._profit_cache = None          # último resultado bom (dict)
        self._profit_cache_ts = 0.0
        self._profit_fail_streak = 0
        self._profit_breaker_open_until = 0.0

        self._sync()

    # =========================================================================
    # Utilitário: chamada bloqueante com timeout real (autocontido, sem
    # depender do engine — pode ser usado/testado isoladamente)
    # =========================================================================
    def _safe_call(self, label, func, timeout, default=None):
        result = [default]
        error = [None]
        done = threading.Event()

        def _runner():
            try:
                result[0] = func()
            except Exception as exc:
                error[0] = exc
            finally:
                done.set()

        threading.Thread(target=_runner, daemon=True).start()
        done.wait(timeout)
        if not done.is_set():
            self._log(f"⏱️ {label} travou >{timeout:.0f}s", "DEBUG")
            return default
        if error[0] is not None:
            self._log(f"⚠️ {label} falhou: {error[0]}", "DEBUG")
            return default
        return result[0]

    # ── atalhos para os helpers já existentes no engine ──────────────────────
    def _log(self, msg, level="INFO"):
        try:
            self.engine._log(msg, level)
        except Exception:
            pass

    def _telegram(self, msg):
        try:
            self.engine.send_telegram(msg)
        except Exception:
            pass

    def _status(self, msg):
        try:
            self.engine._status(msg)
        except Exception:
            pass

    def _has_internet(self):
        try:
            return bool(self.engine._has_internet())
        except Exception:
            return True  # não bloqueia por falso-negativo do próprio teste

    def _sleep_interruptible(self, seconds, reason):
        try:
            return bool(self.engine._loop_active_sleep(seconds, reason))
        except Exception:
            time.sleep(seconds)
            return True

    def _is_running(self):
        return bool(getattr(self.engine, "is_running", True))

    # =========================================================================
    # Sincronização de estado com o engine (compatibilidade com o resto do
    # arquivo, que lê estes atributos diretamente em ~90 lugares)
    # =========================================================================
    def _sync(self):
        e = self.engine
        e.api = self.api
        e.reconnect_count = self.reconnect_count
        e._ws_consecutive_timeouts = self.consecutive_candle_timeouts
        e._ws_candle_timeout_burst = self.candle_timeout_burst
        e._reconnect_fail_streak = self.reconnect_fail_streak
        e._ws_last_event_ts = self.last_event_ts
        e._net_was_down = self.net_was_down
        e._ws_zombie_threads = self.zombie_threads
        e._ws_zombie_pause_until = self.zombie_pause_until
        e._ws_hard_quarantine_until = self.quarantine_until
        e._ws_last_quarantine_ts = self.last_quarantine_ts
        e._ws_quarantine_last_log_ts = self.quarantine_last_log_ts
        e._ws_recovery_in_progress = self.recovery_in_progress
        e._ws_last_recovery_ts = self.last_recovery_ts
        e._ws_streak_start_ts = self.streak_start_ts
        e._ws_auto_pause_notified = self.auto_pause_notified
        e._ws_early_warning_sent = self.early_warning_sent
        e._ws_degrade_streak = self.degrade_streak
        e._ws_degrade_pool_size = self.degrade_pool_size
        e._ws_degrade_stagger = self.degrade_stagger
        e._ws_degrade_pool_until = self.degrade_pool_until
        e._candle_cache = self.candle_cache

    # =========================================================================
    # Fechamento seguro de um adapter descartado (evita sessões fantasma —
    # mesma proteção que existia em _close_new_api_safely, agora centralizada)
    # =========================================================================
    @staticmethod
    def _close_adapter_safely(adapter):
        try:
            iq = getattr(adapter, "_api", None)
            if iq is None:
                return
            try:
                ws_app = getattr(getattr(iq, "api", None), "wss", None)
                if ws_app is not None:
                    ws_app.close()
            except Exception:
                pass
            for attr in ("close", "disconnect", "stop"):
                fn = getattr(iq, attr, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
                    break
        except Exception:
            pass

    # =========================================================================
    # Conexão inicial (login manual pela UI) — não passa pelo backoff/streak,
    # é uma tentativa única e o erro sobe para a UI mostrar na hora.
    # =========================================================================
    def connect_initial(self, email, password, broker, account_type):
        with self._lock:
            self.state = ConnState.RECONNECTING
        adapter = self._create_adapter(broker, email, password)
        check, reason = adapter.connect()
        if not check:
            self._close_adapter_safely(adapter)
            with self._lock:
                self.state = ConnState.DISCONNECTED
            return False, reason, None

        self._safe_call("connect_initial change_balance",
                         lambda: adapter.change_balance(account_type),
                         self.CHANGE_BALANCE_TIMEOUT)

        with self._lock:
            self.api = adapter
            self.state = ConnState.CONNECTED
            self.last_event_ts = time.time()
            self._sync()
        return True, None, adapter

    # =========================================================================
    # force_reconnect() — ÚNICA porta de entrada para reconectar. Todo
    # watchdog do engine (loop congelado, burst de timeout, ordem pendente
    # sem resultado, etc.) chama isto em vez de reimplementar a própria lógica.
    # Protegido por lock: chamadas concorrentes reaproveitam o resultado da
    # que já está em andamento em vez de empilhar logins simultâneos na mesma
    # conta (o que a IQ Option pode penalizar).
    # =========================================================================
    def force_reconnect(self) -> bool:
        acquired = self._reconnect_lock.acquire(timeout=self.RECONNECT_LOCK_TIMEOUT)
        if not acquired:
            return self.state == ConnState.CONNECTED

        try:
            now = time.time()
            if now - self.last_recovery_ts < self.RECONNECT_DEDUP_WINDOW and self.state == ConnState.CONNECTED:
                return True

            with self._lock:
                self.state = ConnState.RECONNECTING
                self._sync()

            ok = self._do_reconnect()

            with self._lock:
                self.last_recovery_ts = time.time()
                if ok:
                    self.reconnect_fail_streak = 0
                    self.auto_pause_notified = False
                    self.early_warning_sent = False
                    self.streak_start_ts = 0.0
                    self.state = ConnState.CONNECTED
                    self._maybe_auto_resume()
                else:
                    if self.reconnect_fail_streak == 0:
                        self.streak_start_ts = now
                    self.reconnect_fail_streak = min(self.reconnect_fail_streak + 1, 99)
                    self._handle_fail_streak(now)
                    self._maybe_pause_engine(now)
                    self.state = ConnState.QUARANTINED if not self._should_pause() else ConnState.PAUSED
                self._sync()
            return ok
        finally:
            self._reconnect_lock.release()

    def _do_reconnect(self) -> bool:
        """Reconecta e SÓ declara sucesso depois de confirmar que os dados
        voltaram a fluir (corrige o bug raiz descrito no topo do arquivo)."""
        try:
            self._log("🔄 Forçando reconexão com a corretora...", "WARN")
            try:
                self.engine.save_session_state()
            except Exception:
                pass

            old_api = self.api
            if old_api is not None:
                self._close_adapter_safely(old_api)

            cfg = getattr(self.engine, "running_config", {}) or {}
            email = cfg.get("email", "")
            password = cfg.get("password", "")
            broker = cfg.get("broker", "IQ Option")
            account_type = cfg.get("account_type", "PRACTICE")

            new_api = self._create_adapter(broker, email, password)

            conn_result = self._safe_call(
                "force_reconnect connect",
                lambda: new_api.connect(),
                self.CONNECT_TIMEOUT,
                default=(False, "timeout"))
            try:
                check, reason = conn_result
            except Exception:
                check, reason = bool(conn_result), ("ok" if conn_result else "timeout")

            if not check:
                self._close_adapter_safely(new_api)
                self._log(f"❌ Reconexão falhou no connect(): {reason}", "ERROR")
                self.begin_quarantine(f"reconexão falhou: {reason}", 60)
                return False

            self._safe_call(
                "force_reconnect change_balance",
                lambda: new_api.change_balance(account_type),
                self.CHANGE_BALANCE_TIMEOUT)

            # ── PASSO DE VERIFICAÇÃO (a correção principal) ──────────────────
            # Antes de declarar "reconectado", confirma que get_candles() de
            # um ativo líquido conhecido realmente responde. É exatamente a
            # etapa que faltava no código antigo e que causava o padrão dos
            # logs: "reconectado" seguido, poucos ciclos depois, de "candles
            # vazios" -> quarentena de novo.
            verified = self._verify_streaming(new_api)
            if not verified:
                self._close_adapter_safely(new_api)
                self._log(
                    "❌ Reconexão rejeitada: socket conectou mas o streaming "
                    "de dados não respondeu na verificação — tratando como "
                    "falha em vez de declarar sucesso enganoso.", "ERROR")
                self.begin_quarantine("verificação de streaming falhou", 60)
                return False

            with self._lock:
                self.api = new_api
                self.reconnect_count += 1
                self.consecutive_candle_timeouts = 0
                self.candle_timeout_burst = 0
                self.last_event_ts = time.time()
                self.zombie_threads = 0
                self.zombie_pause_until = 0.0
                self.quarantine_until = 0.0
                self.candle_cache = {}
                self._sync()

            try:
                # FIX OPCODE-RESET-ON-EVERY-RECONNECT: antes resetávamos
                # _opcode_map_initialized = False em TODA reconexão, forçando
                # uma nova chamada update_ACTIVES_OPCODE() (até 32s bloqueado
                # via get_all_init()) logo no próximo ciclo de ativos. Quando
                # reconexões ocorrem a cada 2-3min (throttling), isso gera
                # chamadas de 32s CONTÍNUAS que competem com get_candles() e
                # get_all_profit() no mesmo WebSocket — causando exatamente os
                # timeouts em cascata que disparam mais reconexões.
                # O mapa de opcodes (nome → id) muda raramente (só quando a
                # corretora adiciona/remove ativos). Agora só resetamos se o
                # mapa nunca foi inicializado OU se a última inicialização foi
                # há mais de 30 minutos — qualquer intervalo menor aproveita
                # o mapa existente, que continua válido.
                opcode_ok = getattr(self.engine, "_opcode_map_initialized", False)
                opcode_ts = getattr(self.engine, "_opcode_map_initialized_ts", 0.0)
                opcode_stale = (time.time() - opcode_ts) > 1800  # >30min
                if not opcode_ok or opcode_stale:
                    self.engine._opcode_map_initialized = False
                    self.engine.last_asset_update = 0
                else:
                    # Mapa recente — força só atualização de ativos (leve),
                    # sem re-rodar get_all_init() de 32s.
                    self.engine.last_asset_update = 0
            except Exception:
                pass

            self._log(
                f"✅ Reconectado e streaming confirmado! "
                f"(Total reconexões: {self.reconnect_count})", "SUCCESS")
            self._telegram(
                f"🔄 <b>Reconectado</b>\n"
                f"Reconexões totais: {self.reconnect_count}\n"
                f"Streaming de dados confirmado antes de retomar.")

            self._try_resync_profit(new_api)
            return True

        except Exception as e:
            self._log(f"❌ Erro durante reconexão: {e}", "ERROR")
            self.begin_quarantine(f"erro na reconexão: {e}", 60)
            return False

    def _verify_streaming(self, adapter) -> bool:
        """Confirma que dados reais voltam a fluir antes de declarar sucesso.

        IMPORTANTE: get_balance()/change_balance() NÃO servem como prova de
        que o streaming voltou — eles já foram chamados com sucesso alguns
        instantes antes (no passo anterior de _do_reconnect) e, na prática,
        continuam respondendo mesmo quando get_candles() está morto (é
        exatamente esse descompasso que causava o bug original: "reconectado"
        seguido de candles vazios). Por isso a verificação exige candles reais
        — tenta alguns ativos candidatos (o mercado pode estar com um deles
        fechado, especialmente fora do horário/fim de semana) antes de
        desistir; não há fallback que aceite sucesso sem candles.
        """
        deadline = time.time() + self.VERIFY_TIMEOUT
        candidates = [self._verify_asset, "EURUSD-OTC", "EURUSD"]
        seen = set()
        candles_ok = False
        for asset in candidates:
            if asset in seen or time.time() >= deadline:
                continue
            seen.add(asset)
            remaining = max(1.0, deadline - time.time())
            candles = self._safe_call(
                f"verify get_candles({asset})",
                lambda a=asset: adapter.get_candles(a, 60, 5, time.time()),
                min(remaining, self.VERIFY_TIMEOUT / len(candidates) * 2))
            if candles:
                candles_ok = True
                break
        if not candles_ok:
            return False

        # FIX VERIFY-SO-TESTA-CANDLES: candles de EURUSD/OTC continuavam
        # respondendo mesmo quando get_all_profit() já estava permanentemente
        # doente (visto no log: 35 reconexões "bem-sucedidas" em ~3h30 com
        # get_all_profit() nunca voltando). A reconexão era declarada sucesso
        # enquanto a causa raiz do problema seguia intacta. Isso NÃO derruba
        # a reconexão (candles são o sinal essencial de streaming vivo — se
        # travássemos aqui, um payout lento bloquearia entradas que nem
        # dependem dele), mas registra o estado real no log em vez de
        # mascará-lo, e alimenta o circuit breaker/streak corretamente por
        # meio do fetcher compartilhado.
        #
        # FIX VERIFY-USA-ADAPTER-ERRADO: passa `adapter` (o NOVO, `adapter`
        # aqui é o parâmetro desta função) explicitamente. Sem isso,
        # get_all_profit_shared() usava self.engine.api por padrão — que
        # neste ponto ainda é o adapter ANTIGO (já fechado em _do_reconnect,
        # só é trocado pelo novo depois que esta verificação passa). Isso
        # fazia toda verificação pós-reconexão testar uma conexão morta,
        # falhar sempre, e inflar o circuit breaker do get_all_profit mesmo
        # quando a reconexão real tinha dado certo — gerando mais
        # quarentenas/reconexões (e mais logins na conta) do que o
        # necessário, o que é o padrão que costuma levar a bloqueio de IP
        # pela corretora.
        profit = self.get_all_profit_shared(timeout=8.0, max_cache_age=0.0, adapter=adapter)
        if not profit:
            self._log(
                "⚠️ Reconexão: candles OK mas get_all_profit() ainda não "
                "respondeu — streaming principal voltou, mas payout/catálogo "
                "de ativos pode continuar degradado (possível throttling "
                "específico desse endpoint).", "WARN")
        return True

    def _try_resync_profit(self, adapter):
        """Diagnóstico best-effort de profit_session — NUNCA sobrescreve o
        valor, nunca derruba a reconexão se algo aqui falhar.

        FIX SALDO-COMPARTILHADO-MULTI-ROBO: esta função ANTES fazia
        `e.profit_session = real_profit`, sobrescrevendo o placar da sessão
        com base em (saldo atual da conta - saldo inicial da conta). Isso
        parte da premissa de que toda variação de saldo da conta pertence a
        este robô — o que é falso se o usuário roda mais de uma instância
        (ou opera manualmente) na mesma conta na IQ Option/Exnova: qualquer
        WIN/LOSS do outro processo é debitado/creditado no mesmo saldo e
        acaba sendo "herdado" por esta sessão no próximo resync, mesmo que
        o profit_session local já estivesse correto (calculado via ID de
        cada ordem). Isso explica placares que não batem com os WINs/LOSSes
        realmente logados por esta instância.

        Agora a função só LOGA a divergência observada, para diagnóstico,
        e nunca aplica o valor — profit_session continua sendo movido
        exclusivamente pelos resultados apurados por ID de ordem
        (check_win_v3/check_win_digital_v2) em cada trade desta sessão."""
        try:
            e = self.engine
            has_pending = bool(getattr(e, "_pending_order", None))
            if has_pending:
                return
            real_balance = self._safe_call(
                "resync get_balance", lambda: adapter.get_balance(), 5.0)
            initial = float(getattr(e, "initial_balance", 0) or 0)
            if not (real_balance and real_balance > 0 and initial > 0):
                return
            real_profit = round(real_balance - initial, 2)
            diff = real_profit - float(getattr(e, "profit_session", 0.0) or 0.0)
            if abs(diff) > 0.10:
                self._log(
                    f"ℹ️ Divergência saldo x profit_session (NÃO aplicada): "
                    f"saldo indicaria lucro={real_profit:.2f}, sessão local "
                    f"registra={float(getattr(e, 'profit_session', 0.0) or 0.0):.2f} "
                    f"(diff={diff:.2f}). Se não há outro robô/operação manual "
                    f"nesta conta, verifique se initial_balance está correto; "
                    f"profit_session desta sessão continua vindo só dos "
                    f"resultados confirmados por ID de cada ordem.", "DEBUG")
        except Exception:
            pass

    # =========================================================================
    # Fetcher único de get_all_profit() — single-flight + cache + circuit
    # breaker. Todo call site do engine que precisa de payout/catálogo de
    # ativos deve chamar ESTE método em vez de self.api.get_all_profit()
    # direto, para que uma falha do endpoint seja vista e tratada uma única
    # vez em vez de 4x em paralelo.
    # =========================================================================
    def get_all_profit_shared(self, timeout: float = None, max_cache_age: float = None,
                               adapter=None):
        """Retorna o último dict de payout válido, respeitando cache e
        circuit breaker. Nunca bloqueia por mais que `timeout`s.

        - Se há cache dentro de `max_cache_age` (default PROFIT_CACHE_TTL):
          retorna na hora, sem chamada de rede.
        - Se o circuito está aberto (falhas recentes demais): retorna o
          cache antigo (se houver) sem tentar de novo, e loga no máximo
          uma vez por janela de cooldown.
        - Caso contrário, dispara UMA chamada real (single-flight — se já
          houver uma em andamento, esta chamada apenas espera o resultado
          dela em vez de iniciar outra).

        FIX VERIFY-USA-ADAPTER-ERRADO: o parâmetro opcional `adapter`
        permite testar um adapter ESPECÍFICO (usado por _verify_streaming
        logo após reconectar, quando self.engine.api ainda aponta para o
        adapter ANTIGO — já fechado — pois só é atualizado depois que a
        verificação passa). Sem isso, toda verificação pós-reconexão
        chamava get_all_profit() contra uma conexão morta, falhava sempre,
        e inflava o circuit breaker mesmo em reconexões bem-sucedidas —
        alimentando mais quarentenas/reconexões (e mais logins na conta)
        do que o necessário.
        """
        timeout = float(timeout if timeout is not None else self.PROFIT_FETCH_TIMEOUT)
        max_cache_age = float(max_cache_age if max_cache_age is not None else self.PROFIT_CACHE_TTL)
        now = time.time()

        with self._profit_lock:
            cache_age = now - self._profit_cache_ts
            if self._profit_cache is not None and cache_age <= max_cache_age:
                return self._profit_cache

            if now < self._profit_breaker_open_until:
                # Circuito aberto: endpoint falhou demais recentemente.
                # Não bate na corretora de novo — devolve o que tiver
                # (mesmo velho) e deixa quem chamou decidir o fallback.
                if self._profit_cache is None or cache_age > 5 * max_cache_age:
                    if now - getattr(self, "_profit_breaker_log_ts", 0.0) > 30:
                        self._profit_breaker_log_ts = now
                        remaining = self._profit_breaker_open_until - now
                        self._log(
                            f"⛔ get_all_profit() em circuit breaker "
                            f"({self._profit_fail_streak} falhas seguidas) — "
                            f"pausando chamadas por mais {remaining:.0f}s.",
                            "WARN")
                return self._profit_cache

            if self._profit_fetch_in_progress:
                # Outra chamada já está em voo — esta thread espera o
                # resultado dela em vez de iniciar uma concorrente.
                wait_event = self._profit_done_event
            else:
                self._profit_fetch_in_progress = True
                self._profit_done_event = threading.Event()
                wait_event = None  # esta thread é quem vai buscar

        if wait_event is not None:
            wait_event.wait(timeout)
            return self._profit_cache

        # Esta thread é responsável por buscar de verdade.
        result = [None]
        error = [None]
        _count_success = False
        _target = adapter if adapter is not None else self.engine.api

        def _runner():
            try:
                result[0] = _target.get_all_profit()
            except Exception as exc:
                error[0] = exc

        t = threading.Thread(target=_runner, daemon=True)
        t.start()
        t.join(timeout)

        with self._profit_lock:
            ok = t.is_alive() is False and result[0] and error[0] is None
            if ok:
                self._profit_cache = result[0]
                self._profit_cache_ts = time.time()
                self._profit_fail_streak = 0
                self._profit_breaker_open_until = 0.0
                _count_success = True
            else:
                reason = "timeout" if t.is_alive() else (error[0] or "vazio")
                self._profit_fail_streak += 1
                # FIX DEGRADE-RECOVERY-BLOCKED-BY-PROFIT-FAIL: antes zerávamos
                # degrade_recovery_successes aqui — o que impedia o pool de ser
                # restaurado mesmo quando os candles estavam fluindo normalmente
                # (o único caso real: endpoint de payout throttlado enquanto o
                # streaming principal estava OK). A falha de get_all_profit() já
                # é sinalizada pelo circuit breaker; não há razão para também
                # bloquear a recuperação do modo economia de API. Só
                # begin_quarantine() (evento de streaming realmente quebrado)
                # deve zerar o contador de recuperação.
                if self._profit_fail_streak >= self.PROFIT_BREAKER_TRIP_AFTER:
                    cooldown = min(
                        self.PROFIT_BREAKER_COOLDOWN_CAP,
                        self.PROFIT_BREAKER_COOLDOWN_BASE
                        * (2 ** min(self._profit_fail_streak - self.PROFIT_BREAKER_TRIP_AFTER, 3)))
                    self._profit_breaker_open_until = time.time() + cooldown
                    self._log(
                        f"⛔ get_all_profit() falhou {self._profit_fail_streak}x seguidas "
                        f"({reason}) — circuit breaker aberto por {cooldown:.0f}s "
                        f"(possível throttling da corretora nesta conta/IP).",
                        "WARN")
                else:
                    self._log(
                        f"⚠️ get_all_profit() falhou ({reason}) — "
                        f"{self._profit_fail_streak}/{self.PROFIT_BREAKER_TRIP_AFTER} "
                        f"antes do circuit breaker.", "DEBUG")
            self._profit_fetch_in_progress = False
            done_event = self._profit_done_event
            self._profit_done_event = None

        if done_event is not None:
            done_event.set()

        if _count_success:
            with self._lock:
                self.degrade_recovery_successes += 1
                self._maybe_reset_degrade_streak_by_success()
        # FIX DEGRADE-RECOVERY-BLOCKED-BY-PROFIT-FAIL: removido o bloco
        # "else: degrade_recovery_successes = 0" que existia aqui. Falhas de
        # get_all_profit não devem bloquear a restauração do pool — só
        # begin_quarantine() (falha real de streaming) deve fazer isso.
        # O circuit breaker já limita as re-tentativas; não é preciso também
        # apagar os sucessos de streaming acumulados pelo note_candle_success.

        # Nota: se a thread de fetch ainda estiver viva após o join (timeout
        # local), ela continua rodando em background e vai preencher o cache
        # quando (se) a corretora responder — próximas chamadas se beneficiam
        # dela sem precisar disparar outra.
        return self._profit_cache

    def note_streaming_success(self):
        """Chamado pelo engine sempre que candles fluem normalmente para
        mais de 1 ativo. Conta como sinal de recuperação real, independente
        de get_all_profit() — permite resetar o degrade_streak mesmo quando
        só o payout está com problema mas o streaming principal já voltou."""
        with self._lock:
            self.degrade_recovery_successes += 1
            self._maybe_reset_degrade_streak_by_success()

    def _maybe_reset_degrade_streak_by_success(self):
        """Deve ser chamado com self._lock já adquirido."""
        if (self.degrade_streak > 0
                and self.degrade_recovery_successes >= self.DEGRADE_STREAK_RESET_SUCCESSES):
            old_streak = self.degrade_streak
            self.degrade_streak = 0
            self.degrade_recovery_successes = 0
            self.degrade_pool_size = 0
            self.degrade_stagger = 0.0
            self.degrade_pool_until = 0.0
            self._sync()
            self._log(
                f"✅ Streaming recuperado de verdade ({self.DEGRADE_STREAK_RESET_SUCCESSES} "
                f"sinais de sucesso seguidos) — saindo do modo economia de API "
                f"(streak {old_streak} → 0, pool restaurado).", "SUCCESS")

    # =========================================================================
    # Quarentena + degradação de pool — mesma lógica/números que já existiam,
    # centralizados aqui como a única fonte de verdade.
    # =========================================================================
    def begin_quarantine(self, reason: str, seconds: float = 45.0):
        with self._lock:
            now = time.time()
            until = now + max(self.QUARANTINE_MIN_SECS, float(seconds or 45.0))
            self.quarantine_until = max(until, self.quarantine_until)
            self.zombie_pause_until = max(until, self.zombie_pause_until)
            self.candle_cache = {}

            if now - self.quarantine_last_log_ts > 20:
                self.quarantine_last_log_ts = now
                self._log(
                    f"🧯 Conexão em quarentena por {int(seconds)}s — {reason}. "
                    f"Scan pausado para não acumular chamadas presas.", "WARN")

            if now - self.last_quarantine_ts > self.DEGRADE_STREAK_RESET_AFTER:
                self.degrade_streak = 0
            self.last_quarantine_ts = now
            self.degrade_streak += 1
            streak = self.degrade_streak
            # Uma quarentena nova é uma falha real — quebra qualquer sequência
            # de sucessos que estivesse sendo contada para o reset antecipado.
            self.degrade_recovery_successes = 0

            pool_size = max(self.DEGRADE_POOL_FLOOR,
                             25 - (streak - 1) * self.DEGRADE_POOL_STEP)
            stagger = min(self.DEGRADE_STAGGER_CAP,
                          (streak - 1) * self.DEGRADE_STAGGER_STEP)
            window = min(self.DEGRADE_WINDOW_CAP,
                        self.DEGRADE_WINDOW_BASE + (streak - 1) * self.DEGRADE_WINDOW_STEP)

            prev_size = self.degrade_pool_size
            self.degrade_pool_size = pool_size
            self.degrade_stagger = stagger
            self.degrade_pool_until = now + window
            self._sync()

        if streak >= 2 and prev_size != pool_size:
            self._log(
                f"🐢 Modo economia de API (quarentena #{streak} em sequência) — "
                f"pool reduzido para {pool_size} ativos + {stagger:.1f}s de "
                f"espaçamento por {int(window // 60)}min.", "WARN")
            if streak == 2:
                self._telegram(
                    f"🐢 <b>Modo economia de API</b>\n"
                    f"Quarentenas de conexão repetidas (possível throttling da "
                    f"corretora). O robô não vai parar — reduzindo o pool para "
                    f"{pool_size} ativos até o streaming normalizar.")

    def start_recovery(self, reason: str, quarantine_secs: float = 45.0) -> bool:
        """Dispara uma reconexão em background, com cooldown exponencial.
        Substitui _ws_start_recovery — mesma semântica, uma única fonte de
        verdade sobre streak/cooldown/auto-pausa."""
        self.begin_quarantine(reason, quarantine_secs)
        now = time.time()
        with self._lock:
            if self.recovery_in_progress:
                return False
            cooldown = min(self.RECOVERY_COOLDOWN_BASE * (2 ** min(self.reconnect_fail_streak, 3)),
                           self.RECOVERY_COOLDOWN_CAP)
            if now - self.last_recovery_ts < cooldown:
                return False
            self.recovery_in_progress = True
            self._sync()

        def _run():
            try:
                if not self._has_internet():
                    self._log(
                        "🌐 Sem internet — pulando tentativa de reconexão até "
                        "a rede voltar.", "WARN")
                else:
                    self.force_reconnect()
            finally:
                with self._lock:
                    self.recovery_in_progress = False
                    self._sync()

        threading.Thread(target=_run, daemon=True).start()
        return True

    def _handle_fail_streak(self, now):
        """Notificações de instabilidade/pausa automática — mesmos limiares
        de antes (aviso na 2ª falha seguida, pausa na 3ª)."""
        streak = self.reconnect_fail_streak
        if (streak >= self.EARLY_WARNING_AT and streak < self.AUTO_PAUSE_AFTER
                and not self.early_warning_sent):
            self.early_warning_sent = True
            self._telegram(
                f"⚠️ <b>Instabilidade de conexão</b>\n"
                f"{streak} tentativas de reconexão falharam seguidas. O robô "
                f"está tentando se recuperar sozinho; se persistir, ele pausa "
                f"automaticamente e avisa aqui.")

    def _should_pause(self) -> bool:
        return self.reconnect_fail_streak >= self.AUTO_PAUSE_AFTER

    def _maybe_pause_engine(self, now):
        e = self.engine
        if self._should_pause() and not getattr(e, "is_paused", False) and not self.auto_pause_notified:
            self.auto_pause_notified = True
            e.is_paused = True
            e._paused_by_connection = True
            start = self.streak_start_ts or now
            mins = max(1, int((now - start) / 60))
            self._log(
                f"🛑 PAUSA AUTOMÁTICA: {self.reconnect_fail_streak} falhas de "
                f"reconexão seguidas (~{mins}min sem operar). Verifique sua "
                f"internet ou o status da corretora e retome manualmente.",
                "ERROR")
            self._telegram(
                f"🛑 <b>ROBÔ PAUSADO AUTOMATICAMENTE</b>\n"
                f"{self.reconnect_fail_streak} tentativas de reconexão "
                f"falharam seguidas (~{mins}min sem operar).\n"
                f"Verifique sua internet ou o status da corretora.\n"
                f"Envie /retomar quando o problema for resolvido.")

    def _maybe_auto_resume(self):
        e = self.engine
        if getattr(e, "is_paused", False) and getattr(e, "_paused_by_connection", False):
            e.is_paused = False
            e._paused_by_connection = False
            self._log("▶️ Conexão recuperada — robô retomado automaticamente.", "SUCCESS")
            self._telegram(
                "▶️ <b>ROBÔ RETOMADO AUTOMATICAMENTE</b>\n"
                "A conexão foi restabelecida e as entradas voltaram a ser "
                "feitas normalmente.")

    # =========================================================================
    # note_candle_timeout / note_candle_success — chamado pelo engine a cada
    # get_candles() bem/mal sucedido (via _api_call_with_timeout), substitui
    # a contagem de burst que antes vivia solta no engine.
    # =========================================================================
    def note_candle_timeout(self):
        with self._lock:
            self.candle_timeout_burst += 1
            burst = self.candle_timeout_burst
            self._sync()
        if burst >= self.CANDLE_BURST_THRESHOLD:
            self.start_recovery(f"{burst} timeouts seguidos em get_candles", 45)

    def note_candle_success(self):
        with self._lock:
            if self.candle_timeout_burst:
                self.candle_timeout_burst = 0
                self._sync()
            # FIX DEGRADE-STREAK-SO-RESETA-POR-SUCESSO: candles fluindo é
            # o sinal mais direto de que o streaming voltou de verdade.
            # Conta junto com get_all_profit_shared() para o reset antecipado
            # do modo economia de API (em vez de depender só de 10min quieto).
            if self.degrade_streak > 0:
                self.degrade_recovery_successes += 1
                self._maybe_reset_degrade_streak_by_success()

    # =========================================================================
    # ensure_alive() — chamado a cada ciclo do loop principal. Substitui o
    # corpo de ensure_connection(): ping rápido, e só entra no backoff
    # completo se o ping falhar de verdade.
    # =========================================================================
    def ensure_alive(self) -> bool:
        if self.api is None:
            return False

        ts_ok = self._safe_call(
            "ensure_alive get_server_timestamp",
            lambda: self.api.get_server_timestamp(), 5.0)
        if ts_ok is not None:
            with self._lock:
                if self.net_was_down:
                    self.net_was_down = False
                    self._log("✅ Conexão restabelecida!", "SUCCESS")
                    self._status("Conexão restaurada — retomando...")
                    self._telegram("✅ <b>Conexão Restaurada</b>\nRetomando operações.")
                self.state = ConnState.CONNECTED
                self._sync()
            self._maybe_auto_resume()
            return True

        self._log("💀 get_server_timestamp() travou/falhou — WS instável. "
                   "Forçando reconexão...", "ERROR")
        try:
            self.engine.save_session_state()
        except Exception:
            pass

        has_net = self._has_internet()
        with self._lock:
            if not self.net_was_down:
                self.net_was_down = True
                self._sync()
        if has_net:
            self._log("⚠️ Conexão com a corretora caiu (rede OK). Reconectando...", "WARN")
            self._status("⚠️ Reconectando...")
            self._telegram("⚠️ <b>Conexão Caiu</b>\nRede OK — reconectando...")
        else:
            self._log("⚠️ Sem internet! Aguardando conexão...", "WARN")
            self._status("⚠️ Sem internet — aguardando rede...")
            self._telegram("⚠️ <b>Sem Internet</b>\nAguardando reconexão...")

        for attempt in range(1, self.ENSURE_MAX_ATTEMPTS + 1):
            if not self._is_running():
                return False
            if not self._has_internet():
                wait = min(5 * attempt, 30)
                self._log(f"🌐 Sem internet. Tentativa {attempt}/"
                           f"{self.ENSURE_MAX_ATTEMPTS} em {wait}s...", "WARN")
                if not self._sleep_interruptible(wait, "ensure_alive_internet"):
                    return False
                continue

            if self.force_reconnect():
                self._log(
                    f"✅ Reconectado (tentativa {attempt} | total: "
                    f"{self.reconnect_count})", "SUCCESS")
                try:
                    self.engine.save_session_state()
                except Exception:
                    pass
                return True

            wait_backoff = min(2 ** attempt, self.ENSURE_BACKOFF_CAP)
            self._log(f"⏳ Aguardando {wait_backoff:.0f}s antes de nova "
                       f"tentativa...", "DEBUG")
            if not self._sleep_interruptible(wait_backoff, "ensure_alive_backoff"):
                return False

        now = time.time()
        with self._lock:
            self._maybe_pause_engine(now)
            self.state = ConnState.PAUSED
            self._sync()
        self._log(
            f"💀 Reconexão falhou após {self.ENSURE_MAX_ATTEMPTS} tentativas. "
            f"Robô pausado (retoma sozinho quando a conexão voltar).", "ERROR")
        return False

    # ── consultas usadas pelo scan loop ───────────────────────────────────────
    def is_quarantined(self) -> bool:
        return time.time() < self.quarantine_until

    def is_degraded(self) -> bool:
        return time.time() < self.degrade_pool_until