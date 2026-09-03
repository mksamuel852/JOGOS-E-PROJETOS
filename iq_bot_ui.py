# =============================================================================
# iq_bot_ui.py — INTERFACE GRÁFICA (Frontend)
# =============================================================================
# Responsabilidade: janela Tkinter, dashboard, logs, configurações e botões.
# NÃO contém nenhuma chamada à API IQ Option, nem threads bloqueantes.
#
# Comunicação com o backend (iq_bot_engine.py):
#   UI → Engine:  cmd_queue.put({"cmd": "...", ...})
#   Engine → UI:  data_queue — lido via root.after(100, _poll_queue)
#
# Como rodar:
#   python iq_bot_ui.py
# =============================================================================

import sys
import time
import threading
import multiprocessing
import queue
import json
import os
import math
import webbrowser
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext, filedialog
from datetime import datetime, timedelta, date

# Verifica iqoptionapi antes de tudo (UI dá mensagem amigável)
try:
    from iqoptionapi.stable_api import IQ_Option  # noqa: F401
    _HAS_IQ = True
except ImportError:
    _HAS_IQ = False

# Matplotlib (opcional — gráficos)
try:
    import numpy as np
    import matplotlib.pyplot as plt
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    from matplotlib.patches import Rectangle
    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False

# Engine (mesmo pacote)
try:
    from iq_bot_engine import BotEngine, _engine_process
    _HAS_ENGINE = True
except ImportError:
    _HAS_ENGINE = False

# =============================================================================
# PALETAS DE TEMA
# =============================================================================
THEMES = {
    "Dark (Padrão)": {
        "bg_main":    "#13131f",
        "bg_card":    "#1c1c2e",
        "bg_lighter": "#26263a",
        "text_main":  "#e8e8f0",
        "text_muted": "#8888aa",
        "primary":    "#7c4dff",
        "secondary":  "#00d4e8",
        "success":    "#00e676",
        "danger":     "#ff5252",
        "warning":    "#ffab00",
        "border":     "#32324a",
    },
    "Light (Claro)": {
        "bg_main":    "#f0f0f8",
        "bg_card":    "#ffffff",
        "bg_lighter": "#e4e4f0",
        "text_main":  "#1a1a2e",
        "text_muted": "#5555aa",
        "primary":    "#5c35cc",
        "secondary":  "#0097a7",
        "success":    "#00c853",
        "danger":     "#d50000",
        "warning":    "#e65100",
        "border":     "#d0d0e8",
    },
    "Neon (Verde)": {
        "bg_main":    "#080810",
        "bg_card":    "#0e0e18",
        "bg_lighter": "#161628",
        "text_main":  "#00ff9f",
        "text_muted": "#007f4f",
        "primary":    "#00ff9f",
        "secondary":  "#00e5ff",
        "success":    "#00ff9f",
        "danger":     "#ff1744",
        "warning":    "#ffea00",
        "border":     "#0a3020",
    },
}

# Mapa de labels de gerenciamento para o card de "máximo"
_MAX_CARD_LABELS = {
    "Masaniello 2.0":              ("Masa 2.0",      "M2"),
    "Martingale":                  ("Max Gale",      "⚡"),
    "Martingale Próximo Sinal":    ("Max Gale PS",   "🔀⚡"),
    "Soros":                       ("Max Soros",     "📈"),
    "Masaniello":                  ("Passo Masani.", "🎯"),
    "Mão Fixa":                    ("Ops Totais",    "📊"),
    "4x2":                         ("4W / 2L",       "🎯"),
    "HYDRA":                        ("Degrau HYDRA",  "🐉"),
    "REGENESIS TOP":                ("Dívida RT",     "♻"),
    "ORION VAULT TURBO":             ("Dívida Orion",  "🛰️"),
    "ORION HYBRID MATRIX":           ("Dívida Hybrid", "🧬"),
    "BUSTERS":                       ("Fase BUSTERS",  "🛡️"),
    "OVERDRIVE SHADOW":              ("Nível Shadow",  "🥷"),
    "Protocolo Neural":              ("Wins Janela",   "🧠"),
    "G.A.F.":                        ("Mão Atual",     "🧮"),
    "SALVATION":                     ("Fase SALVATION", "🕊️"),
}

REMOVED_MANAGEMENTS = {
    "Soros Bifurcado",
    "HYDRA Predador",
    "Fênix",
    "BUSTERS 2.0",
    "Protocolo Neural V2",
}
MANAGEMENT_FALLBACK = "Mão Fixa"
REMOVED_FILTER_KEYS = {
    "use_rate_filter",
    "sw_b_use_rate_filter",
    "use_multi_consensus",
}


def _sanitize_management_name(value):
    return MANAGEMENT_FALLBACK if value in REMOVED_MANAGEMENTS else value


def _sanitize_removed_features_config(config):
    cfg = dict(config or {})
    cfg["management"] = _sanitize_management_name(cfg.get("management", "Martingale"))
    cfg["use_rate_filter"] = False
    cfg["sw_b_use_rate_filter"] = False
    cfg["use_multi_consensus"] = False
    cfg["consensus_strategies"] = []
    return cfg



# =============================================================================
# TOOLTIP PARA TREEVIEW — mostra texto completo da célula ao passar o mouse
# =============================================================================
class _TreeviewTooltip:
    """Exibe tooltip com o conteúdo completo da célula quando o texto é cortado."""
    def __init__(self, tree: "tk.Widget"):
        self._tree   = tree
        self._tip_win = None
        self._tip_id  = None
        tree.bind("<Motion>",   self._on_motion)
        tree.bind("<Leave>",    self._hide)
        tree.bind("<Button-1>", self._hide)

    def _on_motion(self, event):
        row_id = self._tree.identify_row(event.y)
        col_id = self._tree.identify_column(event.x)
        if not row_id or not col_id:
            self._hide()
            return
        try:
            col_index = int(col_id[1:]) - 1
            values    = self._tree.item(row_id, "values")
            text      = values[col_index] if col_index < len(values) else ""
        except Exception:
            self._hide()
            return
        if not text or len(text) < 20:
            self._hide()
            return
        # Agenda tooltip com 600ms de delay
        if self._tip_id:
            self._tree.after_cancel(self._tip_id)
        x = event.x_root + 16
        y = event.y_root + 8
        self._tip_id = self._tree.after(600, lambda: self._show(text, x, y))

    def _show(self, text: str, x: int, y: int):
        self._hide()
        self._tip_win = tw = tk.Toplevel(self._tree)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{x}+{y}")
        tw.attributes("-topmost", True)
        lbl = tk.Label(tw, text=text, justify="left",
                       background="#1e1e2e", foreground="#e0e0e0",
                       relief="solid", borderwidth=1,
                       font=("Segoe UI", 9), padx=6, pady=4,
                       wraplength=420)
        lbl.pack()

    def _hide(self, *_):
        if self._tip_id:
            self._tree.after_cancel(self._tip_id)
            self._tip_id = None
        if self._tip_win:
            try:
                self._tip_win.destroy()
            except Exception:
                pass
            self._tip_win = None

# =============================================================================
# CLASSE PRINCIPAL DA UI
# =============================================================================
class IQBotUI:

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Robô IQ Option v8.0 — Elite Edition")

        # ── Abre maximizado (Windows/Linux). Garante minsize seguro como fallback ──
        self.root.minsize(1200, 780)
        try:
            self.root.state("zoomed")          # Windows
        except Exception:
            try:
                self.root.attributes("-zoomed", True)  # Linux/X11
            except Exception:
                # Fallback: calcula tamanho baseado na tela disponível
                sw = self.root.winfo_screenwidth()
                sh = self.root.winfo_screenheight()
                w  = min(1440, sw)
                h  = min(900,  sh - 60)        # desconta barra de tarefas
                x  = (sw - w) // 2
                y  = (sh - h) // 2
                self.root.geometry(f"{w}x{h}+{x}+{y}")

        # ── Queues de comunicação com o engine ───────────────────────────────
        # O backend roda em processo separado por padrão. Isso isola Tkinter da
        # carga de WebSocket/cálculo/threads do robô e evita congelamentos da UI.
        self._mp_ctx = None
        self._engine_backend = "thread"
        try:
            self._mp_ctx = multiprocessing.get_context("spawn")
            self.cmd_queue  = self._mp_ctx.Queue(maxsize=80)    # UI → Engine
            self.data_queue = self._mp_ctx.Queue(maxsize=300)   # Engine → UI
            self._engine_backend = "process"
        except Exception:
            # Fallback conservador para ambientes onde multiprocessing esteja
            # indisponível; mantém compatibilidade com o modo antigo.
            self.cmd_queue  = queue.Queue(maxsize=50)
            self.data_queue = queue.Queue(maxsize=200)

        # ── Estado local da UI ────────────────────────────────────────────────
        self.is_running      = False
        self.is_paused       = False
        self.is_connected    = False
        self.privacy_mode    = False
        self._bg_active      = False   # modo segundo plano ativo
        self.current_balance = 0.0
        self.profit_session  = 0.0
        self.win_count       = 0
        self.loss_count      = 0
        self.max_gale_val    = 0
        self.start_time      = None
        self.balance_history = []
        self.session_trades  = []
        # FIX BUG-11: removida inicialização duplicada de _analytics_cache/_analytics_cache_size
        # (valores -1/0 inconsistentes com o bloco canônico "PERFORMANCE" abaixo)
        self._hist_row_count       = 0   # PERF: reset contador de linhas do treeview
        self._table_row_count      = 0
        self._streak_history = []
        self._last_dash_update = 0.0
        self._current_os_phase = "idle"
        self._log_buffer     = []
        self._log_history    = []
        self._log_line_count = 0
        self._log_widget_max_lines = 10000
        self._log_archive_max_lines = 100000
        self._log_buffer_max_lines = 20000
        self._log_buffer_keep_lines = 18000
        self._log_flush_batch = 20
        self._log_trim_batch = 250
        self._last_user_event_ts = 0.0  # FIX UI-SPEED: rastreia atividade do usuario
        self._live_entries   = []
        self.available_assets  = []
        self.masaniello_status = ""
        self.initial_balance_session = 0.0
        self._loading_win    = None
        self._session_config = {}
        # _loading_win: janela de loading (inicializada abaixo)

        # ── PERFORMANCE: caches incrementais para evitar O(n) em timers ──────
        self._analytics_cache       = {}
        self._analytics_cache_size  = 0
        self._analytics_last_ms     = 0
        self._analytics_min_interval = 8000
        self._balance_history_cap   = 600

        # ── FREEZE FIX: estado da janela ──────────────────────────────────────
        self._window_minimized = False   # True quando minimizada/segundo plano
        self._restore_pending  = False   # True durante restauração gradual

        # ── BUSTERS Auto-Ciclo ─────────────────────────────────────────────────
        self._busters_cycle_count    = 0     # ciclos completos nesta execução
        self._busters_cycle_profit   = []    # lucro de cada ciclo [float, ...]
        self._busters_cycle_active   = False # True enquanto countdown está rodando
        self._hydra_cycle_count      = 0     # ciclos completos HYDRA
        self._hydra_cycle_profit     = []    # lucro de cada ciclo HYDRA
        self._hydra_cycle_active     = False # True enquanto countdown HYDRA está rodando

        # ── Persistência ──────────────────────────────────────────────────────
        # FIX PYINSTALLER: quando compilado como .exe, __file__ aponta para o diretório
        # temporário _MEIPASS — os JSONs ficam ao lado do .exe, não no _MEIPASS.
        # sys.executable dá o caminho real do .exe em qualquer caso.
        import sys as _sys
        if getattr(_sys, "frozen", False):
            _base_dir = os.path.dirname(os.path.abspath(_sys.executable))
        else:
            _base_dir = os.path.dirname(os.path.abspath(__file__))
        self._base_dir = _base_dir
        self.config_file      = os.path.join(_base_dir, "bot_config.json")
        self.trades_db_file      = os.path.join(_base_dir, "trades_history.json")
        self.daily_stats_file    = os.path.join(_base_dir, "daily_stats.json")
        self.strategy_perf_file  = os.path.join(_base_dir, "strategy_perf.json")
        self.user_config     = self.load_config()
        # BUG-UI-1 FIX: trades_db e strategy_perf carregados em thread para não bloquear startup
        # (trades_history.json pode crescer muito em sessões longas)
        self.trades_db       = {}   # preenchido assincronamente abaixo
        self._strategy_perf_rows = []  # preenchido assincronamente abaixo

        def _load_heavy_data():
            _db  = self._load_trades_db()
            _sp  = self._load_strategy_perf_ui()
            def _apply():
                self.trades_db = _db
                self._strategy_perf_rows = _sp
                if _sp:
                    self._update_strategy_dashboard(_sp)
            self.root.after(0, _apply)
        threading.Thread(target=_load_heavy_data, daemon=True).start()

        # ── Tema ─────────────────────────────────────────────────────────────
        saved_theme = self.user_config.get("theme", "Dark (Padrão)")
        self.current_theme = saved_theme if saved_theme in THEMES else "Dark (Padrão)"
        self.colors = dict(THEMES[self.current_theme])
        self.root.configure(bg=self.colors["bg_main"])

        # ── Variáveis tk ─────────────────────────────────────────────────────
        self._init_tk_vars()

        # ── Engine em thread separada ─────────────────────────────────────────
        self._engine: BotEngine | None = None
        self._engine_thread: threading.Thread | None = None
        self._engine_proc = None
        self._start_engine()

        # ── UI ────────────────────────────────────────────────────────────────
        self.setup_styles()
        self.root.option_add('*TCombobox*Listbox.background', self.colors["bg_lighter"])
        self.root.option_add('*TCombobox*Listbox.foreground', 'white')
        self.root.option_add('*TCombobox*Listbox.selectBackground', self.colors["primary"])
        self.root.option_add('*TCombobox*Listbox.selectForeground', 'white')
        self.setup_ui()

        # ── Poll da fila do engine ────────────────────────────────────────────
        self.root.after(100, self._poll_engine_queue)
        self.root.after(4000, self._engine_backend_watchdog)

        # ── Aplica config salva em todos os widgets APÓS UI estar pronta ─────
        # BUG-UI-2 FIX: removida releitura redundante do JSON (já carregado acima)
        self.root.after(300, lambda: self._apply_config_to_ui(self.user_config))

        # ── Carrega histórico de estratégias salvo ────────────────────────────
        # BUG-UI-1 FIX: carregado em thread acima — este bloco foi removido

        # ── Timer do relógio ──────────────────────────────────────────────────
        self.root.after(1000, self._tick_timer)

        # ── Timer do gráfico (independente — 10s) ────────────────────────────
        self.root.after(10000, self._graph_timer)

        # ── Timer de flush do log (600ms) — PERF: 250ms era desnecessário ────
        self.root.after(600, self._log_flush_timer)

        # FIX UI-SPEED: render pass separado do poll de dados.
        # O poll apenas atualiza estruturas Python; este timer faz os redraws Tk.
        # Intervalo de 250ms: imperceptivel para o usuario, mas libera 75% do
        # event loop para transicoes de aba, hover e animacoes do OS.
        self._render_pending = {}
        self.root.after(250, self._render_pass_timer)

        # ── Verifica retomada de sessão (delay para engine pronto) ───────────
        self.root.after(2000, lambda: self._send_cmd({"cmd": "GET_RESUME_STATE"}))

        # ── Salva config ao fechar janela (garante que senha é persistida) ────
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # ── FREEZE FIX: detecta minimize/restore para gerenciar timers ────────
        # Problema: ao minimizar, timers continuam agendados mas o event loop
        # fica bloqueado. Ao restaurar, TODOS disparam simultaneamente causando
        # spike de CPU de vários segundos.
        # Solução: flag _window_minimized controla quais operações pesadas rodam.
        self._window_minimized = False
        self._restore_pending  = False
        self.root.bind("<Map>",   self._on_window_restore)   # restaurado/maximizado
        self.root.bind("<Unmap>", self._on_window_minimize)  # minimizado/oculto

        # FIX UI-SPEED: rastreia atividade do usuario para ceder CPU ao Tk
        # durante transicoes de aba, cliques e arrasto de janela.
        def _mark_user_active(e=None):
            self._last_user_event_ts = time.monotonic()
        # bind em "<ButtonPress>" e "<B1-Motion>" captura clicks e drag
        self.root.bind_all("<ButtonPress>",   _mark_user_active, add="+")
        self.root.bind_all("<B1-Motion>",     _mark_user_active, add="+")
        self.root.bind_all("<B3-Motion>",     _mark_user_active, add="+")
        self.root.bind_all("<KeyPress>",      _mark_user_active, add="+")

        # ── Agendador ────────────────────────────────────────────────────────
        threading.Thread(target=self._scheduler_thread, daemon=True).start()

        # ── Atualização contínua do header — inicia um único loop recorrente ──
        if not getattr(self, "_header_timer_active", False):
            self.root.after(2500, self._update_header_info)

    # =========================================================================
    # ENGINE — inicia em processo separado, com fallback para thread
    # =========================================================================

    def _sync_engine_paths(self, engine):
        """Aponta arquivos persistentes do engine para a mesma pasta da UI."""
        _base_dir = self._base_dir
        engine.config_file             = os.path.join(_base_dir, "bot_config.json")
        engine.session_file            = os.path.join(_base_dir, "session_state.json")
        engine._cataloger_hist_file    = os.path.join(_base_dir, "cataloger_history.json")
        engine._strategy_perf_file     = os.path.join(_base_dir, "strategy_perf.json")
        engine._daily_stats_file       = os.path.join(_base_dir, "daily_stats.json")
        engine._trades_db_file         = os.path.join(_base_dir, "trades_history.json")

    def _start_engine(self):
        if not _HAS_ENGINE:
            return

        if getattr(self, "_mp_ctx", None) is not None:
            try:
                self._engine = None
                self._engine_thread = None
                self._engine_proc = self._mp_ctx.Process(
                    target=_engine_process,
                    args=(self.cmd_queue, self.data_queue, self._base_dir),
                    name="BotEngineProcess",
                    daemon=True)
                self._engine_proc.start()
                self._append_log("✅ Backend isolado em processo separado.", "SUCCESS")
                return
            except Exception as e:
                self._engine_proc = None
                self._append_log(
                    f"⚠️ Falha ao iniciar backend em processo separado; usando thread: {e}",
                    "WARN")

        # Fallback legado: mantém o robô funcional se multiprocessing falhar.
        self._engine = BotEngine(self.cmd_queue, self.data_queue)
        self._sync_engine_paths(self._engine)
        _loaded_perf = self._engine._load_strategy_perf()
        if _loaded_perf:
            self._engine._strategy_perf_global = _loaded_perf

        def _run():
            self._engine.run()

        self._engine_thread = threading.Thread(target=_run, name="BotEngine", daemon=True)
        self._engine_thread.start()

    def _engine_backend_watchdog(self):
        """Avisa a UI se o processo do backend morrer fora do fluxo normal."""
        try:
            proc = getattr(self, "_engine_proc", None)
            if proc is not None:
                if not proc.is_alive():
                    if not getattr(self, "_engine_dead_reported", False):
                        self._engine_dead_reported = True
                        self.is_running = False
                        self.is_connected = False
                        self._set_status("Backend encerrado inesperadamente")
                        self._append_log(
                            "🚨 Processo do backend encerrou. Reinicie a interface para criar uma nova engine.",
                            "ERROR")
                        try:
                            self._btn_state(self.btn_start, "disabled")
                            self._btn_state(self.btn_stop, "disabled")
                            self._btn_state(self.btn_pause, "disabled")
                            self._btn_state(self.btn_connect, "normal")
                        except Exception:
                            pass
                    return
        except Exception:
            pass
        self.root.after(4000, self._engine_backend_watchdog)

    def _send_cmd(self, msg: dict) -> bool:
        """Envia comando ao engine de forma segura.
        FIX BUG-10: exibe aviso no log quando a fila está cheia (maxsize=50)
        em vez de descartar silenciosamente — impedia STOP/PAUSE de funcionar."""
        cmd = msg.get("cmd", "?") if isinstance(msg, dict) else "?"
        try:
            proc = getattr(self, "_engine_proc", None)
            if proc is not None and not proc.is_alive():
                self._append_log(
                    f"⚠️ Backend inativo — comando '{cmd}' não enviado. Reinicie a interface.",
                    "ERROR")
                return False
        except Exception:
            pass
        try:
            self.cmd_queue.put_nowait(msg)
            return True
        except queue.Full:
            self._append_log(
                f"⚠️ Fila de comandos cheia — '{cmd}' ignorado. "
                "Aguarde um momento e tente novamente.", "WARN")
            return False
        except Exception as e:
            self._append_log(f"⚠️ Falha ao enviar comando '{cmd}': {e}", "ERROR")
            return False

    # =========================================================================
    # POLL DA FILA (roda no main thread via root.after)
    # =========================================================================

    def _poll_engine_queue(self):
        """Drena a data_queue e despacha cada mensagem para o handler correto.
        FREEZE FIX: quando minimizado, processa só msgs críticas (3/ciclo).
        Ao restaurar, o dreno gradual evita spike de CPU.

        FIX LONG-RUN: registra heartbeat para detector de UI travada e força
        garbage collection a cada N ciclos (1000) para sessões longas."""
        # Heartbeat — se a UI não passar por aqui em >30s, está travada
        try:
            self._ui_last_poll_ts = time.time()
        except Exception:
            pass
        # GC periódico — a cada ~1000 polls (≈100s a 100ms) para evitar
        # acumulação de objetos garbage que o GC automático não pega.
        try:
            self._poll_count = getattr(self, '_poll_count', 0) + 1
            if self._poll_count % 1000 == 0:
                import gc
                gc.collect()
        except Exception:
            pass
        try:
            _minimized = getattr(self, "_window_minimized", False)
            processed  = 0

            # Minimizado: processa só 3 msgs por ciclo — mantém fila controlada
            # sem travar ao restaurar. Msgs visuais são descartadas (só trade/stats).
            # Operando normal: 20 por ciclo (era 10 — aumentado para drenar mais rápido).
            # Parado: 30 (drena rápido).
            # FIX UI-FREEZE: limites reduzidos + orcamento de tempo por ciclo.
            # Quando o engine acorda apos freeze, a fila pode ter centenas de msgs.
            # Processar sem limite de tempo trava o Tkinter event loop.
            if _minimized:
                max_msgs = 3
            elif self.is_running:
                max_msgs = 12  # FIX: era 20 - menos msgs por ciclo, UI mais responsiva
            else:
                max_msgs = 20  # FIX: era 30

            _cycle_start = time.monotonic()
            while processed < max_msgs:
                # FIX: orcamento de 40ms por ciclo - libera o event loop
                # mesmo se as mensagens individuais demorarem mais que o esperado
                if time.monotonic() - _cycle_start > 0.040:
                    break
                try:
                    msg = self.data_queue.get_nowait()
                except queue.Empty:
                    break
                t = msg.get("type", "")
                if t == "log":
                    lvl = msg.get("level", "INFO")
                    if lvl not in ("DEBUG", "debug"):
                        self._append_log(msg.get("msg", ""), lvl)
                else:
                    # Minimizado: descarta msgs puramente visuais para não acumular
                    # trabalho que será feito ao restaurar de qualquer forma.
                    if _minimized and t in ("ttz_status", "busters_status",
                                             "orion_status",
                                             "hydra_status", "neural_status",
                                             "hydra_v2_status",
                                             "strategy_perf", "os_phase"):
                        processed += 1
                        continue
                    self._handle_engine_msg(msg)
                processed += 1
        except Exception:
            pass

        # FIX UI-SPEED: se usuario interagiu nos ultimos 80ms (click/tab/drag),
        # adia o proximo poll para dar prioridade ao Tk event loop.
        # Isso elimina o "delay" perceptivel nas transicoes de aba/janela.
        _user_recent = (time.monotonic() - getattr(self, "_last_user_event_ts", 0)) < 0.08
        if _user_recent and self.is_running:
            # Usuario ativo: espera 80ms antes do proximo poll (prioriza Tk)
            self.root.after(80, self._poll_engine_queue)
        else:
            # Normal: 120ms operando (era 100ms), 200ms parado
            interval = 120 if self.is_running else 200
            self.root.after(interval, self._poll_engine_queue)

    def _handle_engine_msg(self, msg: dict):
        t = msg.get("type", "")

        if t == "log":
            self._append_log(msg.get("msg", ""), msg.get("level", "INFO"))

        elif t == "status":
            self._set_status(msg.get("msg", ""))

        elif t == "connected":
            # Loading permanece aberto — aguarda ativos carregarem
            self.is_connected    = True
            self.current_balance = msg.get("balance", 0.0)
            self._update_loading_text(
                "📡 Conectado! Puxando ativos...",
                "Aguarde 3-4 segundos...")
            self._do_dashboard_update()

        elif t == "connect_error":
            self._close_loading_screen()
            self.is_connected = False
            self._btn_state(self.btn_connect, "normal")
            err = msg.get("msg", "Erro desconhecido")
            self._append_log(f"❌ Erro de conexão: {err}", "ERROR")
            self._show_nonblocking_banner("Erro de conexão. Veja o log.", "danger", 7000)

        elif t == "balance":
            _new_bal = msg.get("value", self.current_balance)
            # PERF-12: só agenda update se o saldo mudou pelo menos 1 centavo
            if abs(_new_bal - self.current_balance) > 0.005:
                self.current_balance = _new_bal
                self._schedule_dashboard_update()

        elif t == "assets":
            self._close_loading_screen()   # fecha quando ativos chegam
            self.available_assets = msg.get("list", [])
            # Cache para o painel de Whitelist (botão "adicionar do disponível" e validação)
            self._available_assets_cache = list(self.available_assets)
            if not self.available_assets:
                self._btn_state(self.btn_start, "disabled")
                self._btn_state(self.btn_connect, "normal")
                self._set_status("Conectado, mas nenhum ativo disponível")
                self._append_log(
                    "⚠️ Nenhum ativo disponível para operar. Verifique mercado/payout/conexão.",
                    "ERROR")
                return
            self._btn_state(self.btn_start, "normal")
            # FIX #4: mantém connect desabilitado após conexão bem-sucedida
            # (só reabilita quando o robô para ou a sessão encerra)
            self._btn_state(self.btn_connect, "disabled")
            self._set_status("Conectado! Clique em INICIAR")
            self._append_log(f"✅ {len(self.available_assets)} ativos disponíveis", "SUCCESS")
            # Revalida whitelist agora que temos a lista oficial
            try:
                if hasattr(self, "lbl_asset_whitelist_status"):
                    self._whitelist_validate(silent=True)
            except Exception:
                pass
            try:
                if hasattr(self, "lbl_asset_blacklist_status"):
                    self._blacklist_validate(silent=True)
            except Exception:
                pass
            # FIX UI-03: RESUME_SESSION so pode ser enviado APOS o adapter estar pronto.
            # _offer_resume agora guarda o state em _pending_resume; aqui o despachamos.
            if getattr(self, "_pending_resume", None):
                self._send_cmd({"cmd": "RESUME_SESSION", "state": self._pending_resume})
                self._pending_resume = None

        elif t == "started":
            self.is_running  = True
            self.is_paused   = False
            self.start_time  = datetime.now()
            self._btn_state(self.btn_stop,  "normal")
            self._btn_state(self.btn_start, "disabled")
            self._btn_state(self.btn_connect, "disabled")
            self.toggle_inputs("disabled")
            self._set_status("Robô Rodando...")
            # Reseta status do sistema de Troca de Estratégia
            try:
                if hasattr(self, "lbl_sw_status"):
                    _sw_active = self.combo_strategy.get()
                    self.lbl_sw_status.config(
                        text=f"▶ Ativo: [{_sw_active}]  —  0 trocas",
                        fg=self.colors["success"])
            except Exception:
                pass
            # Nota: update_idletasks() foi removido — causava reentrada no
            # event loop quando chamado dentro de _handle_engine_msg.
            # Os botões já atualizam via root.after() no próximo ciclo.
            self._start_keepalive()

        elif t == "stopped":
            self.is_running = False
            self._btn_state(self.btn_start, "normal")
            self._btn_state(self.btn_stop, "disabled")
            self._btn_state(self.btn_connect, "normal")
            self.toggle_inputs("normal")
            self._set_status("Parado")
            self._stop_keepalive()
            stats = msg.get("stats", {})
            self._apply_stats(stats)
            self._update_db_preview()
            if self.session_trades:
                self.root.after(500, self.show_session_summary)

        elif t == "trade_placed":
            # Log de entrada já é feito pelo engine com info completa (tipo + estratégia).
            # UI apenas atualiza o estado visual sem duplicar o log.
            self._on_live_trade_placed(msg)

        elif t == "trade_result":
            self._on_trade_result(msg)
            self._on_live_trade_result(msg)

        elif t == "live_candles":
            self._on_live_candles(msg)

        elif t == "ai_stats":
            self._on_ai_stats(msg)

        elif t == "stats":
            _changed = self._apply_stats(msg)
            # PERF-16: só agenda dashboard se algo mudou (evita redraw inútil a cada stats)
            if _changed:
                self._schedule_dashboard_update()

        elif t == "adaptive_sw_update":
            _nsw = msg.get("new_sw", 0.0)
            _wr  = msg.get("wr",  0.0)
            _ops = msg.get("ops", 0)
            self._append_log(
                f"📉 Stop Win Adaptativo: assertiv. {_wr:.1f}% ({_ops} ops) "
                f"→ nova meta R${_nsw:.2f}", "WARN")
            # Atualiza o campo visual de stop win para refletir a meta atual
            try:
                self.entry_stop_win.config(state="normal")
                self.entry_stop_win.delete(0, "end")
                self.entry_stop_win.insert(0, f"{_nsw:.2f}")
                self.entry_stop_win.config(state="disabled")
                # Restaura após 3s para o usuário poder editar novamente (se parar o robô)
                self.root.after(3000, lambda: self.entry_stop_win.config(state="normal"))
            except Exception:
                pass
            self._update_risk_bar()

        elif t == "stop_win":
            # ── BUSTERS Auto-Ciclo ────────────────────────────────────────────
            mgmt = getattr(self, "combo_management", None)
            is_busters = mgmt and mgmt.get() == "BUSTERS"
            auto_cycle = (is_busters and
                          getattr(self, "var_busters_auto_cycle", None) and
                          self.var_busters_auto_cycle.get())

            # ── HYDRA Auto-Ciclo ──────────────────────────────────────────────
            is_hydra = mgmt and mgmt.get() == "HYDRA"
            hydra_auto_cycle = (is_hydra and
                                getattr(self, "var_hydra_auto_cycle", None) and
                                self.var_hydra_auto_cycle.get())

            if auto_cycle and not self._busters_cycle_active:
                # Registra lucro do ciclo que acabou
                self._busters_cycle_count += 1
                self._busters_cycle_profit.append(self.profit_session)
                total_profit = sum(self._busters_cycle_profit)

                # Atualiza labels de ciclo
                try:
                    self.lbl_busters_cycle_count.config(
                        text=str(self._busters_cycle_count))
                    self.lbl_busters_cycle_profit.config(
                        text=f"R${total_profit:.2f}",
                        fg=self.colors["success"] if total_profit >= 0 else self.colors["danger"])
                except Exception:
                    pass

                self._append_log(
                    f"🏆 BUSTERS Stop Win! Ciclo #{self._busters_cycle_count} "
                    f"| Lucro: R${self.profit_session:.2f} "
                    f"| Total acumulado: R${total_profit:.2f} "
                    f"| Reiniciando em 5s...", "SUCCESS")

                self._busters_cycle_active = True
                self._busters_cycle_countdown(5)

            elif hydra_auto_cycle and not self._hydra_cycle_active:
                # Registra lucro do ciclo HYDRA que acabou
                self._hydra_cycle_count += 1
                self._hydra_cycle_profit.append(self.profit_session)
                total_profit = sum(self._hydra_cycle_profit)

                # Atualiza labels de ciclo HYDRA
                try:
                    self.lbl_hydra_cycle_count.config(
                        text=str(self._hydra_cycle_count))
                    self.lbl_hydra_cycle_profit.config(
                        text=f"R${total_profit:.2f}",
                        fg=self.colors["success"] if total_profit >= 0 else self.colors["danger"])
                except Exception:
                    pass

                self._append_log(
                    f"🏆 HYDRA Stop Win! Ciclo #{self._hydra_cycle_count} "
                    f"| Lucro: R${self.profit_session:.2f} "
                    f"| Total acumulado: R${total_profit:.2f} "
                    f"| Reiniciando em 5s...", "SUCCESS")

                self._hydra_cycle_active = True
                self._hydra_cycle_countdown(5)

            else:
                # Sem auto-ciclo: verifica se deve fechar o robô
                if getattr(self, "close_on_stop_win", None) and self.close_on_stop_win.get():
                    # Não usa messagebox (bloqueia o event loop) — mostra banner e fecha
                    self._schedule_auto_close("stop_win")
                else:
                    # FIX FREEZE-MSGBOX: messagebox.showinfo bloqueia o event loop.
                    # Usa banner Toplevel auto-destrutivo (fecha em 5s) sem bloquear.
                    self._append_log("🏆 STOP WIN — Meta Batida! Robô parado.", "SUCCESS")
                    self._show_nonblocking_banner("🏆 STOP WIN — Meta Batida!", "success")

        elif t == "stop_loss":
            if getattr(self, "close_on_stop_loss", None) and self.close_on_stop_loss.get():
                self._schedule_auto_close("stop_loss")
            else:
                # FIX FREEZE-MSGBOX: messagebox.showwarning bloqueia o event loop.
                self._append_log("🛑 STOP LOSS ATINGIDO! Robô parado.", "ERROR")
                self._show_nonblocking_banner("🛑 STOP LOSS ATINGIDO!", "danger")

        elif t == "titan_phase":
            _phase  = msg.get("phase", "NORMAL")
            _wins   = msg.get("wins", 0)
            _losses = msg.get("losses", 0)
            _floor  = msg.get("floor", 0.0)
            _icons  = {"TURBO": "⚡", "NORMAL": "🟢", "LENTO": "🟡", "CRITICO": "🔴"}
            _colors = {
                "TURBO":  self.colors.get("primary",  "#7c4dff"),
                "NORMAL": self.colors.get("success",  "#00e676"),
                "LENTO":  self.colors.get("warning",  "#ffab00"),
                "CRITICO":self.colors.get("danger",   "#ff5252"),
            }
            _icon = _icons.get(_phase, "🟢")
            _color = _colors.get(_phase, self.colors.get("text_main", "#fff"))
            _streak = f"{_wins}W" if _wins > 0 else (f"{_losses}L" if _losses > 0 else "—")
            try:
                self.lbl_titan_phase.config(text=f"{_icon} {_phase}", fg=_color)
                self.lbl_titan_streak.config(text=_streak)
                if _floor > 0:
                    self.lbl_titan_lock.config(
                        text=f"🔒 Profit Lock: piso R${_floor:.2f}",
                        fg=self.colors.get("success", "#00e676"))
                else:
                    self.lbl_titan_lock.config(text="🔒 Profit Lock: inativo",
                                                fg=self.colors.get("text_muted", "#888"))
            except Exception:
                pass

        elif t == "gaf_status":
            _gaf_msg = msg.get("msg", "")
            try:
                if hasattr(self, "lbl_gaf_status"):
                    _fg = self.colors.get("text_main", "#fff")
                    if "RESGATE DESTRAVADO" in _gaf_msg:
                        _fg = self.colors.get("danger", "#ff5252")
                    elif "MÃO 0" in _gaf_msg:
                        _fg = self.colors.get("success", "#00e676")
                    else:
                        _fg = self.colors.get("warning", "#ffab00")
                    self.lbl_gaf_status.config(text=_gaf_msg, fg=_fg)
            except Exception:
                pass

        elif t == "salvation_status":
            _salv_msg = msg.get("msg", "")
            try:
                if hasattr(self, "lbl_salvation_status"):
                    _phase = int(msg.get("phase", 1) or 1)
                    _fg_map = {
                        1: self.colors.get("success", "#00e676"),
                        2: self.colors.get("secondary", "#00d4e8"),
                        3: self.colors.get("warning", "#ffab00"),
                        4: self.colors.get("warning", "#ffab00"),
                        5: self.colors.get("danger", "#ff5252"),
                    }
                    _fg = _fg_map.get(_phase, self.colors.get("text_main", "#fff"))
                    self.lbl_salvation_status.config(text=_salv_msg, fg=_fg)
            except Exception:
                pass

        elif t == "masaniello":
            self.masaniello_status = msg.get("status", "")
            if hasattr(self, "lbl_masa_status"):
                try:
                    self.lbl_masa_status.config(text=self.masaniello_status)
                except Exception:
                    pass

        elif t == "prometheus_status":
            phase = msg.get("phase", 1)
            debt  = msg.get("debt",  0.0)
            info  = msg.get("msg",   "")
            hits  = msg.get("phase_hits", {})
            phase_labels = {1:"F1 Base", 2:"F2 Gale", 3:"F3 Soros", 4:"F4 Rec.",
                            5:"F5 ÷2", 55:"F5.5", 6:"F6 Soros", 7:"⚡Resgate"}
            plabel = phase_labels.get(phase, f"F{phase}")
            status_txt = f"🔱 {plabel} | Dívida: ${debt:.2f}"
            # Atualiza card "Fase Atual" no dashboard
            if hasattr(self, "lbl_max_gale_value"):
                try:
                    self.lbl_max_gale_value.config(text=plabel)
                except Exception:
                    pass
            # Atualiza contador de fases

        elif t == "strategy_switch":
            # Atualiza label de status no painel de Troca de Estratégia
            frm   = msg.get("from", "?")
            to    = msg.get("to",   "?")
            wr    = msg.get("wr",   0)
            count = msg.get("count", 0)
            try:
                if hasattr(self, "lbl_sw_status"):
                    c = self.colors
                    self.lbl_sw_status.config(
                        text=f"🔀 #{count} [{frm}] → [{to}]  WR: {wr:.0f}%",
                        fg=c["warning"])
            except Exception:
                pass
            self._append_log(
                f"🔀 Troca de Estratégia #{count}: [{frm}] → [{to}] | WR={wr:.0f}%",
                "WARN")

        elif t == "ttz_status":
            txt     = msg.get("msg", "")
            blocked = msg.get("blocked", False)
            if hasattr(self, "lbl_ttz_status"):
                try:
                    color = self.colors["danger"] if blocked else self.colors["success"]
                    self.lbl_ttz_status.config(text=txt, fg=color)
                except Exception:
                    pass

        elif t == "sorosrec_status":
            txt = msg.get("msg", "")
            if hasattr(self, "lbl_sorosrec_status"):
                try:
                    self.lbl_sorosrec_status.config(text=txt)
                except Exception:
                    pass

        elif t == "resume_offer":
            self._offer_resume(msg.get("state", {}))

        elif t == "session_restored":
            state = msg.get("state", {})
            self._restore_table_from_state(state)
            stats = msg.get("stats") or {
                "profit": state.get("profit_session", 0.0),
                "wins": state.get("win_count", 0),
                "losses": state.get("loss_count", 0),
                "max_gale": state.get("max_gale_reached", 0),
                "balance_history": state.get("balance_history", []),
            }
            if self._apply_stats(stats):
                self._schedule_dashboard_update(force=True)

        elif t == "db_updated":
            self.trades_db = msg.get("trades_db", self.trades_db)
            self._update_db_preview()

        elif t == "session_saved":
            pass  # silencioso

        elif t == "config_loaded":
            # FIX: engine envia config salva ao iniciar → UI preenche todos os campos
            # Sem este handler a mensagem chegava e era descartada silenciosamente.
            cfg = msg.get("config", {})
            if cfg:
                self._apply_config_to_ui(cfg)

        elif t == "busters_status":
            phase     = msg.get("phase",     "f1")
            label     = msg.get("label",     "F1 Aceitacao")
            sub_state = msg.get("sub_state", "base")
            sub_label = msg.get("sub_label", "Base")
            debt      = msg.get("debt",      0.0)
            profit_session = float(msg.get("profit_session", 0.0) or 0.0)
            f1_limit  = float(msg.get("f1_limit", 0.0) or 0.0)
            e0        = msg.get("e0",        0.0)
            e1        = msg.get("e1",        0.0)
            e2        = msg.get("e2",        0.0)
            try:
                f3_recovery_pct = max(1.0, min(100.0, float(msg.get("f3_recovery_pct", 50) or 50)))
            except Exception:
                f3_recovery_pct = 50.0
            progressive_enabled = bool(msg.get("progressive_enabled", False))
            progressive_wins = int(msg.get("progressive_wins", 0) or 0)
            progressive_max = int(msg.get("progressive_max_entries", 0) or 0)
            progressive_next = float(msg.get("progressive_next", 0.0) or 0.0)
            guard_active = bool(msg.get("guard_active", False))
            guard_wins = int(msg.get("guard_wins", 0) or 0)
            guard_target = int(msg.get("guard_target", 0) or 0)
            guard_losses = int(msg.get("guard_loss_streak", 0) or 0)
            f3_recovery_label = f"{f3_recovery_pct:g}%"
            phase_colors = {
                "f1": self.colors["success"],
                "f2": self.colors.get("warning", "#f0a500"),
                "f3": self.colors["danger"],
                "guard": self.colors.get("warning", "#f0a500"),
            }
            phase_icons = {"f1": "🛡️", "f2": "⚡", "f3": "🔴"}
            icon = phase_icons.get(phase, "🛡️")

            if guard_active:
                target_txt = f"/{guard_target}" if guard_target > 0 else ""
                status_txt = (f"{icon} Trava Loss | Divida: R${debt:.2f} | "
                              f"Wins minima {guard_wins}{target_txt} | losses seq {guard_losses}")
            elif phase == "f1":
                # FIX BUSTERS-F1-SESSION-PROFIT: F1 não usa mais "debt" como
                # indicador (fica em R$0,00 até a F2 disparar) — mostra o
                # lucro real da sessão contra o teto que aciona a F2.
                status_txt = (f"{icon} {label} | "
                              f"Sessão: R${profit_session:+.2f} / gatilho -R${f1_limit:.2f}")
                if progressive_enabled and progressive_wins > 0 and progressive_next > 0:
                    limit_txt = f"/{progressive_max}" if progressive_max > 0 else ""
                    status_txt += f" | Progressivo W{progressive_wins}{limit_txt}: próx R${progressive_next:.2f}"
            elif phase == "f2":
                next_info = (f" | Soros e1=R${e1:.2f} e2=R${e2:.2f}"
                             if sub_label != "Base" and e1 > 0 else "")
                status_txt = (f"{icon} {label} — {sub_label} | "
                              f"Dívida total: R${debt:.2f}{next_info}")
            else:  # f3 — soros 2 entradas com 50% da dívida (F3 v2)
                next_parts = []
                if e1 > 0:
                    next_parts.append(f"P1=R${e1:.2f}")
                if e2 > 0:
                    next_parts.append(f"P2=R${e2:.2f}")
                next_info = f" | {' '.join(next_parts)}" if next_parts else ""
                meta = round(debt * (f3_recovery_pct / 100.0), 2) if debt > 0 else 0
                status_txt = (f"{icon} {label} — {sub_label} | "
                              f"Dívida: R${debt:.2f} | Meta {f3_recovery_label}: R${meta:.2f}{next_info}")
            try:
                if hasattr(self, "lbl_busters_status"):
                    self.lbl_busters_status.config(
                        text=status_txt,
                        fg=phase_colors.get("guard" if guard_active else phase, self.colors["text_main"]))
                # Atualiza o card Max-Gale do dashboard com a fase BUSTERS
                if hasattr(self, "lbl_max_gale_value") and self.combo_management.get() == "BUSTERS":
                    self.lbl_max_gale_value.config(text=label)
            except Exception:
                pass

        elif t == "orion_status":
            debt = float(msg.get("debt", 0.0) or 0.0)
            phase = msg.get("phase", "probe")
            mode = msg.get("mode", "probe")
            asset = msg.get("asset", "")
            target = float(msg.get("target", 0.0) or 0.0)
            next_amt = float(msg.get("next", 0.0) or 0.0)
            freeze = int(msg.get("freeze", 0) or 0)
            burst = int(msg.get("burst", 0) or 0)
            burst_max = int(msg.get("burst_max", 0) or 0)
            top_count = int(msg.get("top_count", 0) or 0)
            top_required = int(msg.get("top_required", 0) or 0)
            ops = int(msg.get("ops", 0) or 0)
            probe_ops = int(msg.get("probe_ops", 0) or 0)
            debt_probe_count = int(msg.get("debt_probe_count", 0) or 0)
            debt_probe_max = int(msg.get("debt_probe_max", 0) or 0)
            fallback_active = bool(msg.get("fallback_active", False))
            is_hybrid = bool(msg.get("hybrid", False))
            hybrid_step = int(msg.get("hybrid_step", 0) or 0)
            hybrid_total = int(msg.get("hybrid_total", 0) or 0)
            hybrid_wins = int(msg.get("hybrid_wins", 0) or 0)
            hybrid_target_wins = int(msg.get("hybrid_target_wins", 0) or 0)
            hybrid_soros_step = int(msg.get("hybrid_soros_step", 0) or 0)
            hybrid_soros_max = int(msg.get("hybrid_soros_max", 0) or 0)
            hybrid_gale_left = int(msg.get("hybrid_gale_left", 0) or 0)
            phase_lbl = {
                "probe": "Sonda",
                "base": "Base",
                "recovery": "Recovery",
                "turbo": "Turbo",
                "freeze": "Gelo",
                "flex_recovery": "Recovery Flex",
                "hybrid": "Hybrid",
                "hybrid_masa": "Masaniello",
                "hybrid_turbo": "Turbo Hybrid",
                "hybrid_soros": "Soros Hybrid",
                "hybrid_gale": "Micro-gale",
                "hybrid_safe": "Safe",
                "hybrid_wait": "Safe Wait",
            }.get(phase, phase or "ORION")
            mode_lbl = {
                "probe": "Sonda",
                "base": "Base",
                "recovery": "Recuperação",
                "turbo": "Turbo",
                "freeze": "Gelo",
                "flex_recovery": "Recuperação Flex",
                "hybrid_masa": "Masaniello",
                "hybrid_turbo": "Turbo Hybrid",
                "hybrid_soros": "Soros",
                "hybrid_gale": "Micro-gale",
                "hybrid_safe": "Safe",
                "hybrid_wait": "Safe Wait",
                "flex_hybrid": "Hybrid Flex",
            }.get(mode, str(mode))
            icon = "🧬" if is_hybrid else "🛰️"
            txt = (f"{icon} {phase_lbl} — {mode_lbl} | Dívida: R${debt:.2f} | "
                   f"Próx: R${next_amt:.2f} | Ops: {ops}/{probe_ops}")
            if top_required > 0:
                txt += f" | Top: {top_count}/{top_required}"
            if target > 0:
                txt += f" | Alvo: R${target:.2f}"
            if burst_max > 0 and burst > 0:
                txt += f" | Rajada: {burst}/{burst_max}"
            if freeze > 0:
                txt += f" | Gelo: {freeze} op"
            if debt > 0 and debt_probe_max > 0:
                txt += f" | Sondas dívida: {debt_probe_count}/{debt_probe_max}"
            if is_hybrid and hybrid_total > 0:
                txt += f" | Ciclo: {hybrid_wins}/{hybrid_target_wins}W {hybrid_step}/{hybrid_total}"
            if is_hybrid and hybrid_soros_max > 0 and hybrid_soros_step > 0:
                txt += f" | Soros: {hybrid_soros_step}/{hybrid_soros_max}"
            if is_hybrid and hybrid_gale_left > 0:
                txt += f" | Micro-gale: {hybrid_gale_left}"
            if fallback_active:
                txt += " | FLEX"
            if asset:
                txt += f" | Ativo: {asset}"
            try:
                if hasattr(self, "lbl_orion_status"):
                    if debt <= 0:
                        color = self.colors["success"]
                    elif mode in ("turbo", "hybrid_turbo", "hybrid_gale"):
                        color = self.colors["danger"]
                    elif mode in ("recovery", "flex_recovery", "hybrid_masa", "hybrid_soros", "hybrid_safe", "flex_hybrid"):
                        color = self.colors.get("warning", "#f0a500")
                    else:
                        color = self.colors["secondary"]
                    self.lbl_orion_status.config(text=txt, fg=color)
                if (hasattr(self, "lbl_max_gale_value") and
                        self.combo_management.get() in ("ORION VAULT TURBO", "ORION HYBRID MATRIX")):
                    self.lbl_max_gale_value.config(text=f"R${debt:.2f}")
            except Exception:
                pass

        elif t == "regenesis_status":
            debt = float(msg.get("debt", 0.0) or 0.0)
            losses = int(msg.get("losses", 0) or 0)
            phase = msg.get("phase", "")
            mode = msg.get("mode", "base")
            asset = msg.get("asset", "")
            target = float(msg.get("target", 0.0) or 0.0)
            next_amt = float(msg.get("next", 0.0) or 0.0)
            top_count = int(msg.get("top_count", 0) or 0)
            top_required = int(msg.get("top_required", 0) or 0)
            test_count = int(msg.get("test_count", 0) or 0)
            test_target = int(msg.get("test_target", 0) or 0)
            soros_attempt = int(msg.get("soros_attempt", 0) or 0)
            soros_step = int(msg.get("soros_step", 0) or 0)
            soros_required = int(msg.get("soros_required", 0) or 0)
            phase_lbl = {
                "f1_test": "F1 Teste",
                "f2_recovery": "F2 Recovery",
                "f3_soros": "F3 Soros",
                "f4_test": "F4 Cautela",
                "f4_recovery": "F4 Recovery",
                "f5_test": "F5 Loop",
                "f5_recovery": "F5 Recovery",
            }.get(phase, phase or "REGENESIS")
            mode_lbl = {
                "base": "Base",
                "test": "Teste",
                "soros": "Soros",
                "compress": "Teste",
                "recovery": "Top Recovery",
            }.get(mode, str(mode))
            txt = (f"♻ {phase_lbl} — {mode_lbl} | Dívida: R${debt:.2f} | "
                   f"Loss seq: {losses} | Próx: R${next_amt:.2f}")
            if test_target > 0 and mode == "test":
                txt += f" | Teste: {test_count}/{test_target}"
            if top_required > 0 and mode in ("test", "recovery", "soros"):
                txt += f" | Top: {top_count}/{top_required}"
            if mode == "soros" and soros_required > 0:
                txt += f" | Soros: T{soros_attempt} {soros_step}/{soros_required}"
            if asset:
                txt += f" | Ativo: {asset}"
            if target > 0:
                txt += f" | Alvo: R${target:.2f}"
            try:
                if hasattr(self, "lbl_regenesis_status"):
                    color = (self.colors["success"] if debt <= 0
                             else self.colors.get("warning", "#f0a500")
                             if mode != "recovery" else self.colors["danger"])
                    self.lbl_regenesis_status.config(text=txt, fg=color)
                if hasattr(self, "lbl_max_gale_value") and self.combo_management.get() == "REGENESIS TOP":
                    self.lbl_max_gale_value.config(text=f"R${debt:.2f}")
            except Exception:
                pass

        elif t == "busters_20_status":
            # BUSTERS 2.0 — 4 fases
            ph    = msg.get("phase", "f1")
            ph_lb = msg.get("phase_label", "F1 Base")
            sub   = msg.get("sub", "base")
            debt  = msg.get("debt", 0.0)
            atts  = msg.get("attempts", 0)
            f3_f  = msg.get("f3_fails", 0)
            f4_l  = msg.get("f4_losses", 0)
            paused= msg.get("paused", False)
            phase_colors = {
                "f1": self.colors["success"],
                "f2": self.colors.get("warning", "#f0a500"),
                "f3": self.colors.get("danger", "#ff5252"),
                "f4": "#cc0000",
            }
            phase_icons = {"f1": "🛡️", "f2": "⚡", "f3": "🔴", "f4": "🏥"}
            icon = phase_icons.get(ph, "🛡️")
            sub_lbl = {"base": "Base", "e1": "Soros E1", "e2": "Soros E2"}.get(sub, "")
            if paused:
                status_txt = f"⏸️ BUSTERS 2.0 PAUSA | Dívida: R${debt:.2f}"
            elif ph == "f1":
                status_txt = f"{icon} {ph_lb} | Dívida: R${debt:.2f}"
            elif ph == "f2":
                status_txt = (f"{icon} {ph_lb} — {sub_lbl} | "
                              f"Dívida: R${debt:.2f} | Tentativas: {atts}")
            elif ph == "f3":
                status_txt = (f"{icon} {ph_lb} — {sub_lbl} | "
                              f"Dívida: R${debt:.2f} | Falhas F3: {f3_f}")
            else:
                status_txt = (f"{icon} {ph_lb} | "
                              f"Dívida: R${debt:.2f} | Losses F4: {f4_l}")
            try:
                if hasattr(self, "lbl_b20_status"):
                    self.lbl_b20_status.config(
                        text=status_txt,
                        fg=phase_colors.get(ph, self.colors["text_main"]))
            except Exception:
                pass

        elif t == "hydra_v2_status":
            # FIX #1: handler do painel HYDRA V2 ao vivo.
            # Recebe: asset, hostility_score, hostility_label, payout_pct,
            # wins, losses, signals, wr_pct, loss_streak, blocked_until.
            try:
                asset       = msg.get("asset", "—")
                h_score     = msg.get("hostility_score", 0)
                h_label     = msg.get("hostility_label", "NORMAL")
                payout_pct  = msg.get("payout_pct", 0)
                wins        = msg.get("wins", 0)
                losses      = msg.get("losses", 0)
                signals     = msg.get("signals", 0)
                wr_pct      = msg.get("wr_pct", 0.0)
                loss_streak = msg.get("loss_streak", 0)
                blocked_until = msg.get("blocked_until", 0.0)
                brain_risk  = msg.get("brain_risk", 0)
                brain_label = msg.get("brain_label", "OK")

                # Cor segundo a hostilidade
                color_map = {
                    "NORMAL":   self.colors["success"],
                    "SUSPEITO": self.colors.get("warning", "#f0a500"),
                    "HOSTIL":   self.colors.get("warning", "#f0a500"),
                    "PROIBIDO": self.colors["danger"],
                }
                fg = color_map.get(h_label, self.colors["text_main"])

                # Ícone por status
                icon_map = {
                    "NORMAL": "🟢", "SUSPEITO": "🟡",
                    "HOSTIL": "🟠", "PROIBIDO": "🔴",
                }
                icon = icon_map.get(h_label, "🛡️")

                # Quarentena
                import time as _t
                quar_txt = ""
                if blocked_until and blocked_until > _t.time():
                    mins_left = int((blocked_until - _t.time()) / 60) + 1
                    quar_txt = f" | 🚧 quarentena {mins_left}min"

                status_txt = (
                    f"{icon} {asset} | Hostilidade: {h_label} ({h_score}/100) "
                    f"| Cerebro: {brain_label} ({brain_risk}/100) | Payout: {payout_pct:.0f}% | "
                    f"WR: {wins}/{signals} ({wr_pct:.0f}%) | L-streak: {loss_streak}{quar_txt}"
                )
                if hasattr(self, "lbl_hydra_v2_status"):
                    self.lbl_hydra_v2_status.config(text=status_txt, fg=fg)
            except Exception:
                pass

        elif t == "hydra_v3_status":
            # Handler do painel HYDRA V3 ao vivo.
            try:
                asset        = msg.get("asset", "—")
                personality  = msg.get("personality", "?")
                candle_type  = msg.get("candle_type", "?")
                trap_risk    = msg.get("trap_risk", 0)
                call_score   = msg.get("call_score", 0)
                put_score    = msg.get("put_score", 0)
                payout_pct   = msg.get("payout_pct", 0)
                wins         = msg.get("wins", 0)
                signals      = msg.get("signals", 0)
                wr_pct       = msg.get("wr_pct", 0.0)
                loss_streak  = msg.get("loss_streak", 0)
                blocked_until = msg.get("blocked_until", 0.0)

                persona_colors = {
                    "trend_clean":          self.colors.get("success", "#27c93f"),
                    "trap_trend":           self.colors.get("warning", "#f0a500"),
                    "lateral_killer":       self.colors.get("danger", "#e74c3c"),
                    "reversal_programmed":  "#9b59b6",
                    "pullback_manipulator": self.colors.get("warning", "#f0a500"),
                    "bait_candle":          self.colors.get("danger", "#e74c3c"),
                    "dead_market":          self.colors.get("danger", "#e74c3c"),
                    "turbo_spike":          self.colors.get("danger", "#e74c3c"),
                }
                persona_icons = {
                    "trend_clean":          "🟢",
                    "trap_trend":           "🟡",
                    "lateral_killer":       "🔴",
                    "reversal_programmed":  "🟣",
                    "pullback_manipulator": "🟠",
                    "bait_candle":          "🔴",
                    "dead_market":          "⚫",
                    "turbo_spike":          "⚡",
                }
                fg   = persona_colors.get(personality, self.colors["text_main"])
                icon = persona_icons.get(personality, "🧠")

                import time as _t
                quar_txt = ""
                if blocked_until and blocked_until > _t.time():
                    mins_left = int((blocked_until - _t.time()) / 60) + 1
                    quar_txt = f" | 🚧 quarentena {mins_left}min"

                status_txt = (
                    f"{icon} {asset} | Persona: {personality} | "
                    f"Candle: {candle_type} | Trap:{trap_risk}/100 | "
                    f"C:{call_score:.0f}% P:{put_score:.0f}% | "
                    f"Payout:{payout_pct:.0f}% | WR:{wins}/{signals} ({wr_pct:.0f}%) | "
                    f"L-streak:{loss_streak}{quar_txt}"
                )
                if hasattr(self, "lbl_hydra_v3_status"):
                    self.lbl_hydra_v3_status.config(text=status_txt, fg=fg)
            except Exception:
                pass

        elif t == "strategy_perf":
            # Throttle: não redesenha se já foi feito há menos de 30s
            _now = time.monotonic()
            if _now - getattr(self, "_last_strat_dash", 0) > 30:
                self._last_strat_dash = _now
                rows = msg.get("rows", [])
                self.root.after(200, lambda r=rows: self._update_strategy_dashboard(r))

        elif t == "neural_status":
            try:
                if hasattr(self, "lbl_neural_status"):
                    self.lbl_neural_status.config(
                        text=msg.get("msg", ""),
                        fg=self.colors.get("secondary", "#00d4e8"))
            except Exception:
                pass



    # =========================================================================
    # TRADE RESULT → atualiza tabela e gráfico
    # =========================================================================

    def _on_trade_result(self, msg: dict):
        asset     = msg.get("asset",     "?")
        direction = msg.get("direction", "?")
        result    = msg.get("result",    "?")
        profit    = msg.get("profit",    0.0)
        detail    = msg.get("detail",    "")
        hora      = msg.get("hora",      datetime.now().strftime("%H:%M:%S"))
        # FIX BUG-UI-C: EMPATE não é "loss" — tag correto para coloração da tabela
        if result == "WIN":
            tag = "win"
        elif result == "EMPATE":
            tag = "empate"
        else:
            tag = "loss"
        # Lucro formatado: empate mostra $0.00 em vez de -$0.00
        pstr = f"+${profit:.2f}" if profit > 0 else ("$0.00" if result == "EMPATE" else f"-${abs(profit):.2f}")

        # ── Atualiza apenas o estado de dados (sem UI) ──────────────────────
        # Trade log local — limitado a 500 entradas
        # FIX SOROS-ANALYTICS: armazena raw_profit (impacto real no saldo) separado de
        # "lucro" (valor de exibição, que em Soros LOSS mostra apenas a entrada base).
        # raw_profit é usado em cálculos de drawdown/pico; lucro é usado na tabela.
        self.session_trades.append({
            "hora": hora, "ativo": asset, "dir": direction.upper(),
            "result": result, "lucro": pstr, "info": detail,
            "strategy": msg.get("strategy", ""),
            "raw_profit": msg.get("raw_profit", profit),
        })
        if len(self.session_trades) > 500:
            self.session_trades = self.session_trades[-500:]

        # Streak history
        # FIX INC-03: empate é neutro — não adiciona "L" ao streak histórico.
        # Antes: "W" if WIN else "L" fazia EMPATE virar LOSS, podendo acionar
        # alerta de losses seguidos incorretamente após 2+ empates consecutivos.
        if result == "WIN":
            self._streak_history.append("W")
        elif result == "LOSS":
            self._streak_history.append("L")
        # EMPATE: não altera streak (stake devolvida — resultado neutro)
        self._streak_history = self._streak_history[-12:]

        # Live entries
        self._live_entries.append({
            "hora": hora, "ativo": asset, "dir": direction.upper(),
            "result": result, "lucro": pstr,
        })
        self._live_entries = self._live_entries[-30:]

        # ── Agenda atualizações visuais separadas para não bloquear a fila ──
        # after(0) → executa no próximo idle do event loop, sem bloquear agora
        # FIX UI-SPEED: after(30) em vez de after(0) -- da 30ms para transicoes
        self.root.after(30, lambda: self._render_trade_result(
            hora, asset, direction, result, pstr, tag, detail, msg, profit))

    def _render_trade_result(self, hora, asset, direction, result,
                             pstr, tag, detail, msg, profit):
        """Renderiza todas as atualizações visuais de um trade de uma vez.
        Chamado via after(0) para não bloquear o drain da data_queue."""
        try:
            c = self.colors

            # 1. Tabela histórico — mantém max 300 linhas sem chamar get_children() toda vez
            try:
                self.tree.insert("", 0,
                    values=(hora, asset, direction.upper(), result, pstr, detail),
                    tags=(tag,))
                # Incrementa contador local — evita get_children() O(n) a cada trade
                self._hist_row_count = getattr(self, "_hist_row_count", 0) + 1
                if self._hist_row_count > 300:
                    children = self.tree.get_children()
                    if children:
                        self.tree.delete(children[-1])
                    self._hist_row_count = 300
            except Exception:
                pass

            # 2. Streak canvas
            try:
                canvas = self.streak_canvas
                canvas.delete("all")
                if not self._streak_history:
                    canvas.create_text(5, 11, anchor="w",
                        text="— sem operações —",
                        fill=c["text_muted"], font=("Segoe UI", 9))
                else:
                    r, gap, x = 8, 5, 10
                    for res in self._streak_history:
                        col = c["success"] if res == "W" else c["danger"]
                        brd = "#00b050" if res == "W" else "#c62828"
                        canvas.create_oval(x-r, 11-r, x+r, 11+r,
                                           fill=col, outline=brd, width=1)
                        x += (r * 2) + gap
                    canvas.config(width=max(220, x + 4))
                # Alerta streak
                loss_streak = 0
                for res in reversed(self._streak_history):
                    if res == "L": loss_streak += 1
                    else: break
                if loss_streak >= 3:
                    self.lbl_streak_alert.config(
                        text=f"⚠️ {loss_streak} losses seguidos!", fg=c["danger"])
                    self.streak_card.config(bg="#3a1020")
                    self.root.after(800, lambda: self.streak_card.config(bg=c["bg_card"]))
                elif loss_streak == 2:
                    self.lbl_streak_alert.config(text="⚡ 2 losses seguidos", fg=c["warning"])
                    self.streak_card.config(bg=c["bg_card"])
                else:
                    self.lbl_streak_alert.config(text="", fg=c["success"])
                    self.streak_card.config(bg=c["bg_card"])
            except Exception:
                pass

            # 3. Barra de risco (barato — só coords)
            try:
                self._update_risk_bar()
            except Exception:
                pass

            # 4. Status OVERDRIVE ao vivo (só texto)
            try:
                if (hasattr(self, "lbl_os_status") and
                        hasattr(self, "combo_management") and
                        self.combo_management.get() == "OVERDRIVE SHADOW"):
                    _os_p = getattr(self, "_current_os_phase", "idle")
                    _phase_map = {
                        "idle":      ("🥷 Base WIN — aguardando novo sinal", c["success"]),
                        "gale":      ("🥷 Gale ativo...", c["warning"]),
                        "overdrive": ("⚡ OVERDRIVE armado!", c["danger"]),
                        "soros":     ("💰 SOROS armado!", c["secondary"]),
                    }
                    txt, col = _phase_map.get(_os_p, ("🥷 Aguardando sinal...", c["secondary"]))
                    self.lbl_os_status.config(text=txt, fg=col)
            except Exception:
                pass

            # 5. Troca de estratégia
            try:
                if hasattr(self, "lbl_sw_status") and self.use_strategy_switch.get():
                    _sw_strat = msg.get("strategy", self.combo_strategy.get())
                    _color = c["secondary"] if _sw_strat != self.combo_strategy.get() else c["success"]
                    _cur_txt = self.lbl_sw_status.cget("text") if hasattr(self.lbl_sw_status, "cget") else ""
                    if "🔀" not in _cur_txt:
                        self.lbl_sw_status.config(text=f"▶ Ativa: [{_sw_strat}]", fg=_color)
            except Exception:
                pass

            # 6. Footer histórico
            try:
                self._update_history_footer()
            except Exception:
                pass

            # 7. Live canvas — redesenha event-driven (não mais em loop de 100ms)
            try:
                self._redraw_live_entries()
            except Exception:
                pass

            # 8. Analytics: invalidar cache para próxima visualização (não processa agora)
            # A reconstrução acontece somente quando o usuário abre a aba Analytics
            # ou após 8s de intervalo — evita O(n) a cada 10 trades.
            try:
                self._analytics_cache_size = -1  # marca cache como dirty (força rebuild na próxima abertura)
            except Exception:
                pass

        except Exception:
            pass

    def _update_strategy_dashboard(self, rows: list):
        """Atualiza a tabela de performance por estratégia (todas as sessões)."""
        try:
            if not hasattr(self, 'tree_strat'):
                return
            tree = self.tree_strat

            # Salva seleção para restaurar depois
            for item in tree.get_children():
                tree.delete(item)

            parsed = []
            for row in rows:
                wins   = row.get("wins",   0)
                losses = row.get("losses", 0)
                total  = wins + losses
                if total == 0:
                    continue
                pct = wins / total * 100
                parsed.append({
                    "strategy":      row.get("strategy",      "?"),
                    "confluencias":  row.get("confluencias",  "Nenhuma"),
                    "gerenciamento": row.get("gerenciamento", "?"),
                    "wins":    wins,
                    "losses":  losses,
                    "total":   total,
                    "pct":     pct,
                })

            # Ordena: assertividade desc, depois total desc
            parsed.sort(key=lambda r: (-r["pct"], -r["total"]))

            for r in parsed:
                pct_str = f"{r['pct']:.1f}%"
                tag = ("strat_win"  if r["pct"] >= 60 else
                       "strat_ok"   if r["pct"] >= 50 else "strat_loss")
                tree.insert("", tk.END,
                            values=(r["strategy"], r["confluencias"], r["gerenciamento"],
                                    r["wins"], r["losses"], r["total"], pct_str),
                            tags=(tag,))
        except Exception:
            pass

    def _apply_stats(self, stats: dict):
        """Aplica snapshot de estatísticas vindas do engine.
        PERF: dirty-check — só agenda dashboard update se algo realmente mudou."""
        _changed = False
        if "profit" in stats:
            _v = stats["profit"]
            if _v != self.profit_session:
                self.profit_session = _v; _changed = True
        if "wins" in stats:
            _v = stats["wins"]
            if _v != self.win_count:
                self.win_count = _v; _changed = True
        if "losses" in stats:
            _v = stats["losses"]
            if _v != self.loss_count:
                self.loss_count = _v; _changed = True
        if "max_gale" in stats:
            self.max_gale_val = stats["max_gale"]
        if "balance" in stats:
            _v = stats["balance"]
            if abs(_v - self.current_balance) > 0.005:
                self.current_balance = _v; _changed = True
        if "balance_history" in stats:
            bh = stats["balance_history"]
            # BUGFIX: engine envia [] nos ciclos intermediários (throttle a cada 10 trades).
            # Nunca sobrescrever balance_history com lista vazia — isso zeraria o gráfico.
            if bh:
                _cap = getattr(self, "_balance_history_cap", 600)
                self.balance_history = bh[-_cap:] if len(bh) > _cap else bh
            else:
                # Ciclo intermediário: adiciona ponto local para curva contínua
                from datetime import datetime as _dt
                _now_h = _dt.now().strftime("%H:%M")
                _cur_p = stats.get("profit", self.profit_session)
                if not self.balance_history or self.balance_history[-1][1] != _cur_p:
                    self.balance_history.append((_now_h, _cur_p))
                    _cap = getattr(self, "_balance_history_cap", 600)
                    if len(self.balance_history) > _cap:
                        self.balance_history = self.balance_history[-_cap:]
        if "trades" in stats:
            self.session_trades  = stats["trades"]
        # Atualiza card Nível Shadow ao vivo para OVERDRIVE SHADOW
        if (stats.get("os_phase") is not None
                and hasattr(self, "lbl_max_gale")
                and hasattr(self, "combo_management")
                and self.combo_management.get() == "OVERDRIVE SHADOW"):
            _os_ph  = stats.get("os_phase", "idle")
            _os_lvl = stats.get("martingale_level", 0)
            _phase_map = {
                "idle":      ("0",   self.colors.get("text_muted", "#888")),
                "gale":      (str(_os_lvl), self.colors.get("warning", "#f0a500")),
                "overdrive": ("OD",  self.colors.get("danger",  "#e53935")),
                "soros":     ("SOROS", self.colors.get("success", "#00c853")),
            }
            _txt, _col = _phase_map.get(_os_ph, (str(_os_lvl), self.colors.get("text_main", "#fff")))
            # FIX BUG12: guarda fase atual para _do_dashboard_update não sobrescrever
            _prev_ph = getattr(self, '_current_os_phase', 'idle')
            self._current_os_phase = _os_ph
            try:
                self.lbl_max_gale.config(text=_txt, fg=_col)
            except Exception:
                pass
            # FIX: transição para idle após OD/SOROS loss → força dashboard imediato
            # sem throttle, para garantir que profit/balance reflitam o valor correto
            if _os_ph == "idle" and _prev_ph in ("overdrive", "soros"):
                self._schedule_dashboard_update(force=True)
                _changed = True  # garante que o return abaixo não bloqueia este caso
        # Atualiza card Fase PSB ao vivo para Soros Bifurcado
        if (stats.get("psb_phase") is not None
                and hasattr(self, "lbl_max_gale")
                and hasattr(self, "combo_management")
                and self.combo_management.get() == "Soros Bifurcado"):
            _psb_ph  = stats.get("psb_phase", "F1")
            _psb_cn  = stats.get("psb_cycle_num", 0)
            _psb_phase_map = {
                "F1":  (f"#{_psb_cn + 1} F1",  self.colors.get("text_muted",  "#888")),
                "F2A": (f"#{_psb_cn} F2A",      self.colors.get("warning",     "#f0a500")),
                "F2B": (f"#{_psb_cn} F2B",      self.colors.get("secondary",   "#00d4e8")),
            }
            _ptxt, _pcol = _psb_phase_map.get(_psb_ph, (f"F1", self.colors.get("text_muted", "#888")))
            try:
                self.lbl_max_gale.config(text=_ptxt, fg=_pcol)
            except Exception:
                pass
        return _changed  # PERF-16: retorna se houve mudança real

    # =========================================================================
    # VARIÁVEIS TK
    # =========================================================================

    def _init_tk_vars(self):
        uc = self.user_config
        self.debug_mode           = tk.BooleanVar(value=uc.get("debug_mode",           False))
        self.use_cataloger        = tk.BooleanVar(value=uc.get("use_cataloger",        False))
        self.use_best_signal_selection = tk.BooleanVar(value=uc.get("use_best_signal_selection", False))
        self.use_strategy_switch  = tk.BooleanVar(value=uc.get("use_strategy_switch",  False))
        # Filtros da Estratégia B (Troca de Estratégia)
        self.sw_b_use_trend_filter  = tk.BooleanVar(value=uc.get("sw_b_use_trend_filter",  False))
        self.sw_b_use_doji_filter   = tk.BooleanVar(value=uc.get("sw_b_use_doji_filter",   False))
        self.sw_b_use_rate_filter   = tk.BooleanVar(value=False)
        self.sw_b_use_balance_filter= tk.BooleanVar(value=uc.get("sw_b_use_balance_filter",False))
        self.sw_b_use_spike_filter  = tk.BooleanVar(value=uc.get("sw_b_use_spike_filter",  False))
        self.use_rate_filter      = tk.BooleanVar(value=False)
        self.use_trend_filter     = tk.BooleanVar(value=uc.get("use_trend_filter",     False))
        self.use_strong_trend_filter = tk.BooleanVar(value=uc.get("use_strong_trend_filter", False))
        self.use_pre_backtest     = tk.BooleanVar(value=uc.get("use_pre_backtest",     False))
        self.use_realtime_payout  = tk.BooleanVar(value=uc.get("use_realtime_payout",  False))
        self.use_remote_control   = tk.BooleanVar(value=uc.get("use_remote_control",   False))
        self.mute_system_alerts   = tk.BooleanVar(value=uc.get("mute_system_alerts",   False))
        # Print da Entrada — envia p/ Telegram o gráfico da vela+região no momento da entrada
        self.send_entry_chart     = tk.BooleanVar(value=uc.get("send_entry_chart",     False))
        self.use_atomic_clock     = tk.BooleanVar(value=uc.get("use_atomic_clock",     False))
        self.use_market_thermometer = tk.BooleanVar(value=uc.get("use_market_thermometer", False))
        self.use_doji_filter      = tk.BooleanVar(value=uc.get("use_doji_filter",      False))
        self.use_candle_balance_filter = tk.BooleanVar(value=uc.get("use_candle_balance_filter", False))
        self.use_spike_filter     = tk.BooleanVar(value=uc.get("use_spike_filter",     False))
        # Filtro de Qualidade de Ativo
        self.use_quality_filter        = tk.BooleanVar(value=uc.get("use_quality_filter",        True))
        self.qf_block_synthetic        = tk.BooleanVar(value=uc.get("qf_block_synthetic",        True))
        self.qf_block_exotic_fx        = tk.BooleanVar(value=uc.get("qf_block_exotic_fx",        True))
        self.qf_block_meme_crypto      = tk.BooleanVar(value=uc.get("qf_block_meme_crypto",      True))
        self.qf_block_us_stocks_hours  = tk.BooleanVar(value=uc.get("qf_block_us_stocks_hours",  True))
        self.use_living_brain     = tk.BooleanVar(value=uc.get("use_living_brain",     True))
        self.use_living_brain_shadow = tk.BooleanVar(value=uc.get("living_brain_shadow_enabled", True))
        self.use_living_brain_regime = tk.BooleanVar(value=uc.get("living_brain_regime_enabled", True))
        self.use_living_brain_masa_pressure = tk.BooleanVar(value=uc.get("living_brain_masa_pressure", True))
        # ── ICO — Índice de Confiabilidade OTC ───────────────────────────────
        self.use_otc_ico          = tk.BooleanVar(value=uc.get("use_otc_ico",          False))
        # ── Filtro de Desvio de Preço (Mercado Aberto / não-OTC) ─────────────
        self.filtrar_desvio_preco = tk.BooleanVar(value=uc.get("filtrar_desvio_preco", False))
        # ── Validação por IA externa (LLM) — gate final antes da entrada ─────
        self.use_ai_validation = tk.BooleanVar(value=uc.get("use_ai_validation", False))
        self.ai_fail_open      = tk.BooleanVar(value=uc.get("ai_fail_open", True))
        # Auto IA (Sombra) — demais IAs configuradas analisam cada sinal só
        # pra registro (nunca gate a entrada); usado pra medir assertividade.
        self.use_auto_ia       = tk.BooleanVar(value=uc.get("use_auto_ia", False))
        # ── Cadeia de fallback entre múltiplos provedores de IA (grátis) ────
        # Ordem de prioridade fixa: Groq → Gemini → Z.ai. Se o provedor da
        # vez falhar (erro, rate-limit, chave inválida), o engine passa
        # automaticamente pro próximo habilitado — ver _ai_providers_chain
        # e _ai_llm_validate_entry no iq_bot_engine.py.
        _uc_providers = uc.get("ai_providers") or []
        _uc_prov_map = {p.get("provider"): p for p in _uc_providers if isinstance(p, dict)}
        _uc_legacy_provider = str(uc.get("ai_provider", "groq") or "groq").strip().lower()
        self.ai_groq_enabled = tk.BooleanVar(
            value=("groq" in _uc_prov_map) if _uc_providers else (_uc_legacy_provider == "groq"))
        self.ai_gemini_enabled = tk.BooleanVar(
            value=("gemini" in _uc_prov_map) if _uc_providers else (_uc_legacy_provider == "gemini"))
        self.ai_zai_enabled = tk.BooleanVar(value=("zai" in _uc_prov_map))
        # ── ICO IA 2.0 — Configurações da IA Direcional ──────────────────────
        self.use_ico_ai              = tk.BooleanVar(value=uc.get("use_ico_ai",              False))
        self.ico_ai_block_bait       = tk.BooleanVar(value=uc.get("ico_ai_block_bait",       True))
        self.ico_ai_block_hostile    = tk.BooleanVar(value=uc.get("ico_ai_block_hostile",    True))
        self.ico_ai_block_weak_close = tk.BooleanVar(value=uc.get("ico_ai_block_weak_close", True))
        self.ico_ai_use_memory       = tk.BooleanVar(value=uc.get("ico_ai_use_memory",       True))
        self.use_multi_timeframe  = tk.BooleanVar(value=uc.get("use_multi_timeframe",  False))
        self.stop_only_profit     = tk.BooleanVar(value=uc.get("stop_only_profit",     False))
        self.var_masa_guard       = tk.BooleanVar(value=uc.get("masaniello_guard_enabled", False))
        self.var_global_loss_pause = tk.BooleanVar(value=uc.get("use_global_loss_pause", False))
        # ── Juros Compostos / Porcentagem da Banca ────────────────────────────
        self.amount_pct    = tk.BooleanVar(value=uc.get("amount_pct",    False))
        self.stop_win_pct  = tk.BooleanVar(value=uc.get("stop_win_pct",  False))
        self.stop_loss_pct = tk.BooleanVar(value=uc.get("stop_loss_pct", False))
        # ── Stop Win Adaptativo ───────────────────────────────────────────────
        self.use_adaptive_stop_win = tk.BooleanVar(value=uc.get("use_adaptive_stop_win", False))
        self.use_news_filter      = tk.BooleanVar(value=uc.get("use_news_filter",      False))
        self.use_recovery_cycles  = tk.BooleanVar(value=uc.get("use_recovery_cycles",  False))
        self.use_session_duration = tk.BooleanVar(value=uc.get("use_session_duration", True))
        # ── Surf da Tendência: padrões de vela extras (combo) ─────────────────
        # Desligados por padrão — não mudam o comportamento de quem já usa a
        # estratégia até o usuário optar por ativar cada um.
        self.surf_flag_pattern     = tk.BooleanVar(value=uc.get("surf_flag_pattern",     False))
        self.surf_breakout_confirm = tk.BooleanVar(value=uc.get("surf_breakout_confirm", False))
        self.surf_tweezer_bonus    = tk.BooleanVar(value=uc.get("surf_tweezer_bonus",    False))
        self.use_daily_report     = tk.BooleanVar(value=uc.get("use_daily_report",     False))
        self.daily_report_time    = tk.StringVar(value=uc.get("daily_report_time",     "23:55"))
        self.use_ttz_autopause    = tk.BooleanVar(value=uc.get("use_ttz_autopause",    False))
        self.use_pin_lock         = tk.BooleanVar(value=uc.get("use_pin_lock",         False))
        self.app_pin              = tk.StringVar(value=uc.get("app_pin",               ""))
        self.use_scheduler        = tk.BooleanVar(value=uc.get("use_scheduler",        False))
        self.scheduler_start_time = tk.StringVar(value=uc.get("scheduler_start_time", "09:00"))
        # BUG-UI-8: caches planos lidos pela _scheduler_thread (evita get() fora do mainthread)
        self._sched_enabled_cache = uc.get("use_scheduler",        False)
        self._sched_time_cache    = uc.get("scheduler_start_time", "09:00")
        self.use_scheduler.trace_add(
            "write", lambda *_: setattr(self, "_sched_enabled_cache", self.use_scheduler.get()))
        self.scheduler_start_time.trace_add(
            "write", lambda *_: setattr(self, "_sched_time_cache", self.scheduler_start_time.get()))
        self.use_background_mode  = tk.BooleanVar(value=uc.get("use_background_mode",  False))
        # ── Fechar robô ao atingir Stop ───────────────────────────────────────
        self.close_on_stop_win    = tk.BooleanVar(value=uc.get("close_on_stop_win",  False))
        self.close_on_stop_loss   = tk.BooleanVar(value=uc.get("close_on_stop_loss", False))
        # ── Trava Pré-Stop Loss (pode ser desativada p/ qualquer gerenciamento) ─
        self.stop_loss_lock_enabled = tk.BooleanVar(value=uc.get("stop_loss_lock_enabled", True))
        self.ttz_block_red        = tk.BooleanVar(value=uc.get("ttz_block_red",        True))
        self.ttz_block_orange     = tk.BooleanVar(value=uc.get("ttz_block_orange",     True))
        self.ttz_block_yellow     = tk.BooleanVar(value=uc.get("ttz_block_yellow",     False))
        self.ttz_block_green      = tk.BooleanVar(value=uc.get("ttz_block_green",      False))
        self.use_multi_consensus        = tk.BooleanVar(value=False)
        self.input_widgets        = []
        self.lockable_widgets     = []  # checkbuttons + listbox — travados ao iniciar

    # =========================================================================
    # ESTILOS
    # =========================================================================

    def setup_styles(self):
        c = self.colors
        style = ttk.Style()
        style.theme_use('clam')
        style.configure(".",
            background=c["bg_main"], foreground=c["text_main"],
            fieldbackground=c["bg_lighter"], font=("Segoe UI", 10),
            borderwidth=0, relief="flat")
        style.configure("Card.TFrame",   background=c["bg_card"])
        style.configure("TNotebook",     background=c["bg_card"], borderwidth=0)
        style.configure("TNotebook.Tab", background=c["bg_card"], foreground=c["text_muted"],
                        padding=[16, 8], font=("Segoe UI", 10, "bold"), borderwidth=0)
        style.map("TNotebook.Tab",
            background=[("selected", c["primary"]), ("active", c["bg_lighter"])],
            foreground=[("selected", "#ffffff"),    ("active", "#dddddd")])

        # Botão padrão — disabled claramente acinzentado
        style.configure("TButton", font=("Segoe UI", 10, "bold"), background=c["bg_lighter"],
                        foreground="white", borderwidth=0, padding=[10, 7])
        style.map("TButton",
                  background=[("active", c["primary"]), ("disabled", "#252535")],
                  foreground=[("disabled", "#555566")])

        # INICIAR — verde vivo; desativado = verde muito escuro + texto fantasma
        style.configure("Start.TButton", background=c["success"], foreground="#071408",
                        font=("Segoe UI", 13, "bold"), padding=[24, 16])
        style.map("Start.TButton",
                  background=[("active", "#00c853"), ("disabled", "#0d2416")],
                  foreground=[("disabled", "#1a4020")])

        # PARAR — vermelho vivo; desativado = cinza escuro (não vermelho)
        style.configure("Stop.TButton", background=c["danger"], foreground="#ffffff",
                        font=("Segoe UI", 13, "bold"), padding=[24, 16])
        style.map("Stop.TButton",
                  background=[("active", "#cc2200"), ("disabled", "#222228")],
                  foreground=[("disabled", "#444450")])

        # CONECTAR (Accent) — roxo; desativado = cinza escuro
        style.configure("Accent.TButton", background=c["primary"], foreground="#ffffff",
                        font=("Segoe UI", 10, "bold"), padding=[12, 16])
        style.map("Accent.TButton",
                  background=[("active", "#6030dd"), ("disabled", "#1e1e30")],
                  foreground=[("disabled", "#444460")])
        style.configure("TEntry", fieldbackground=c["bg_lighter"], foreground=c["text_main"],
                        insertcolor=c["text_main"], borderwidth=1, relief="flat", padding=[6, 5])
        style.configure("TCombobox", fieldbackground=c["bg_lighter"], foreground=c["text_main"],
                        arrowcolor=c["text_muted"], borderwidth=0, padding=[4, 5])
        style.map("TCombobox",
            fieldbackground=[("readonly", c["bg_lighter"])],
            selectbackground=[("readonly", c["primary"])])
        style.configure("Treeview", background=c["bg_card"], foreground=c["text_main"],
                        fieldbackground=c["bg_card"], rowheight=32, borderwidth=0,
                        font=("Consolas", 9))
        style.configure("Treeview.Heading", background=c["bg_lighter"], foreground=c["primary"],
                        font=("Segoe UI", 10, "bold"), relief="flat", padding=[8, 8])
        style.map("Treeview", background=[("selected", c["primary"])],
                  foreground=[("selected", "#ffffff")])
        style.configure("TScrollbar", background=c["bg_lighter"], troughcolor=c["bg_card"],
                        arrowcolor=c["text_muted"], borderwidth=0, relief="flat")
        style.map("TScrollbar", background=[("active", c["primary"])])
        style.configure("TCheckbutton", background=c["bg_card"], foreground=c["text_main"],
                        focuscolor=c["primary"])
        style.map("TCheckbutton",
            background=[("active", c["bg_card"])],
            indicatorcolor=[("selected", c["primary"]), ("!selected", c["bg_lighter"])])
        style.configure("TLabelframe", background=c["bg_card"], bordercolor=c["border"],
                        relief="solid", borderwidth=1)
        style.configure("TLabelframe.Label", background=c["bg_card"], foreground=c["primary"],
                        font=("Segoe UI", 10, "bold"))
        style.configure("TSeparator", background=c["border"])

    # =========================================================================
    # LAYOUT PRINCIPAL
    # =========================================================================

    def setup_ui(self):
        c = self.colors
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        # ── Header ───────────────────────────────────────────────────────────
        self._build_header()

        # ── Corpo principal (esquerda: config | direita: dashboard+info) ─────
        main = tk.Frame(self.root, bg=c["bg_main"])
        main.grid(row=1, column=0, sticky="nsew", padx=6, pady=4)
        main.columnconfigure(0, weight=0)
        main.columnconfigure(1, weight=1)
        main.rowconfigure(0, weight=1)

        # Painel esquerdo: abas de configuração
        left = tk.Frame(main, bg=c["bg_card"], width=560)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
        left.grid_propagate(False)
        self._build_config_panel(left)

        # Painel direito: dashboard + info
        right = tk.Frame(main, bg=c["bg_main"])
        right.grid(row=0, column=1, sticky="nsew")
        right.rowconfigure(0, weight=0)
        right.rowconfigure(1, weight=1)
        right.columnconfigure(0, weight=1)
        self._build_dashboard(right)
        self._build_info_area(right)

        # ── Barra de status ───────────────────────────────────────────────────
        self._build_status_bar()

    # ── HEADER ────────────────────────────────────────────────────────────────

    def _build_header(self):
        c = self.colors
        header = tk.Frame(self.root, bg=c["bg_card"], pady=8)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)

        # ── Coluna 0: Logo + versão + badge de modo ───────────────────────────
        logo_frame = tk.Frame(header, bg=c["bg_card"])
        logo_frame.grid(row=0, column=0, rowspan=2, padx=(16, 8), sticky="w")

        tk.Label(logo_frame, text="🤖  ROBÔ IQ OPTION",
                 font=("Segoe UI", 17, "bold"),
                 bg=c["bg_card"], fg=c["primary"]).pack(side="left")

        # Badge modo conta (REAL / DEMO)
        self._badge_mode = tk.Label(logo_frame, text="  DEMO  ",
                 font=("Segoe UI", 8, "bold"), bg=c["warning"], fg="#000000",
                 padx=4, pady=1, relief="flat")
        self._badge_mode.pack(side="left", padx=(10, 0))

        tk.Label(header, text="v8.1 Elite  |  Processos Separados  |  BUSTERS™",
                 font=("Segoe UI", 8), bg=c["bg_card"], fg=c["text_muted"]
                 ).grid(row=1, column=0, padx=(16, 0), sticky="w")

        # ── Coluna 1: indicador de status ao vivo (centro) ───────────────────
        live_frame = tk.Frame(header, bg=c["bg_card"])
        live_frame.grid(row=0, column=1, rowspan=2, sticky="")

        # Bolinha de conexão
        self._conn_dot = tk.Canvas(live_frame, width=12, height=12,
                                    bg=c["bg_card"], highlightthickness=0)
        self._conn_dot.pack(side="left", padx=(0, 4))
        self._conn_oval = self._conn_dot.create_oval(1, 1, 11, 11,
                                                      fill="#555566", outline="")

        self._hdr_conn_lbl = tk.Label(live_frame, text="Desconectado",
                 font=("Segoe UI", 9, "bold"), bg=c["bg_card"], fg=c["text_muted"])
        self._hdr_conn_lbl.pack(side="left")

        # Separador vertical
        tk.Label(live_frame, text="  │  ", bg=c["bg_card"], fg=c["border"],
                 font=("Segoe UI", 12)).pack(side="left")

        # Estratégia ativa
        self._hdr_strat_lbl = tk.Label(live_frame, text="Estratégia: —",
                 font=("Segoe UI", 9), bg=c["bg_card"], fg=c["text_muted"])
        self._hdr_strat_lbl.pack(side="left")

        tk.Label(live_frame, text="  │  ", bg=c["bg_card"], fg=c["border"],
                 font=("Segoe UI", 12)).pack(side="left")

        # Payout
        self._hdr_payout_lbl = tk.Label(live_frame, text="Payout: —",
                 font=("Segoe UI", 9), bg=c["bg_card"], fg=c["text_muted"])
        self._hdr_payout_lbl.pack(side="left")

        # ── Coluna 2: Botões de ação ──────────────────────────────────────────
        btn_bar = tk.Frame(header, bg=c["bg_card"])
        btn_bar.grid(row=0, column=2, rowspan=2, padx=8, sticky="e")

        def _hbtn(text, cmd, bg=None, fg=None):
            return tk.Button(btn_bar, text=text, bg=bg or c["bg_lighter"],
                      fg=fg or c["text_muted"], relief="flat", cursor="hand2",
                      font=("Segoe UI", 9), padx=8, pady=3,
                      command=cmd)

        _hbtn("📊 Histórico", self.show_history_window).pack(side="left", padx=2)
        _hbtn("🖥️ Apresentação", self.open_presentation_mode).pack(side="left", padx=2)
        _hbtn("📸 Screenshot", self._take_screenshot).pack(side="left", padx=2)
        _hbtn("🔒 Bloquear", self.lock_app).pack(side="left", padx=2)

        # ── Coluna 3: Tema + relógio ──────────────────────────────────────────
        right_frame = tk.Frame(header, bg=c["bg_card"])
        right_frame.grid(row=0, column=3, rowspan=2, padx=(4, 14), sticky="e")

        theme_frame = tk.Frame(right_frame, bg=c["bg_card"])
        theme_frame.pack(anchor="e")
        tk.Label(theme_frame, text="Tema:", bg=c["bg_card"],
                 fg=c["text_muted"], font=("Segoe UI", 9)).pack(side="left", padx=4)
        self.combo_theme = ttk.Combobox(theme_frame, values=list(THEMES.keys()),
                                         width=13, state="readonly")
        self.combo_theme.set(self.current_theme)
        self.combo_theme.pack(side="left")
        self.combo_theme.bind("<<ComboboxSelected>>", self._change_theme)

        # Relógio no header
        self._hdr_clock = tk.Label(right_frame, text="00:00:00",
                 font=("Consolas", 11, "bold"), bg=c["bg_card"], fg=c["secondary"])
        self._hdr_clock.pack(anchor="e", pady=(4, 0))
        self._tick_header_clock()

        # ── Animação da bolinha de conexão ────────────────────────────────────
        self._conn_pulse_state = False
        self._tick_conn_pulse()

    def _tick_header_clock(self):
        """Atualiza o relógio no header a cada segundo."""
        try:
            self._hdr_clock.config(text=datetime.now().strftime("%H:%M:%S"))
        except Exception:
            pass
        self.root.after(1000, self._tick_header_clock)

    def _tick_conn_pulse(self):
        """Pulsa a bolinha de conexão quando conectado e rodando."""
        # FREEZE FIX: skip canvas op quando minimizado
        if not getattr(self, "_window_minimized", False):
            try:
                if self.is_running:
                    self._conn_pulse_state = not self._conn_pulse_state
                    color = self.colors["success"] if self._conn_pulse_state else "#007744"
                    self._conn_dot.itemconfig(self._conn_oval, fill=color)
                elif self.is_connected:
                    self._conn_dot.itemconfig(self._conn_oval, fill=self.colors["warning"])
                else:
                    self._conn_dot.itemconfig(self._conn_oval, fill="#555566")
            except Exception:
                pass
        self.root.after(1200, self._tick_conn_pulse)  # PERF: 1200ms (era 700ms)

    def _take_screenshot(self):
        """Salva screenshot da janela principal."""
        try:
            from tkinter import filedialog as _fd
            path = _fd.asksaveasfilename(
                defaultextension=".png",
                filetypes=[("PNG", "*.png")],
                initialfile=f"robo_screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png")
            if not path:
                return
            try:
                from PIL import ImageGrab
                x = self.root.winfo_rootx()
                y = self.root.winfo_rooty()
                w = self.root.winfo_width()
                h = self.root.winfo_height()
                img = ImageGrab.grab(bbox=(x, y, x+w, y+h))
                img.save(path)
                self._append_log(f"📸 Screenshot salvo em: {path}", "SUCCESS")
            except ImportError:
                messagebox.showinfo("Screenshot", f"Instale Pillow para screenshots:\npip install Pillow")
        except Exception as e:
            self._append_log(f"⚠️ Screenshot falhou: {e}", "WARN")

    def _update_header_info(self):
        """Atualiza labels dinâmicos do header (modo, estratégia, payout).
        BUG-UI-7 FIX: cache de último valor evita .config() sem mudança real.
        Também pula quando minimizado."""
        self._header_timer_active = True
        # Não renderiza quando minimizado
        if getattr(self, "_window_minimized", False):
            self.root.after(4000, self._update_header_info)
            return
        try:
            _hc = getattr(self, "_header_cache", {})

            # Badge modo conta
            acc = self.combo_account.get() if hasattr(self, "combo_account") else "PRACTICE"
            if acc != _hc.get("acc"):
                _hc["acc"] = acc
                if acc == "REAL":
                    self._badge_mode.config(text="  REAL  ", bg=self.colors["danger"], fg="white")
                else:
                    self._badge_mode.config(text="  DEMO  ", bg=self.colors["warning"], fg="#000")

            # Estratégia
            strat = self.combo_strategy.get() if hasattr(self, "combo_strategy") else "—"
            if strat != _hc.get("strat"):
                _hc["strat"] = strat
                self._hdr_strat_lbl.config(text=f"Estratégia: {strat or '—'}")

            # Payout
            pay = self.entry_payout.get() if hasattr(self, "entry_payout") else "—"
            if pay != _hc.get("pay"):
                _hc["pay"] = pay
                self._hdr_payout_lbl.config(text=f"Payout: {pay}%")

            # Status conexão
            conn_state = ("running" if self.is_running
                          else "connected" if self.is_connected else "off")
            if conn_state != _hc.get("conn"):
                _hc["conn"] = conn_state
                if self.is_running:
                    self._hdr_conn_lbl.config(text="🟢 Operando",    fg=self.colors["success"])
                elif self.is_connected:
                    self._hdr_conn_lbl.config(text="🟡 Conectado",   fg=self.colors["warning"])
                else:
                    self._hdr_conn_lbl.config(text="⚫ Desconectado", fg=self.colors["text_muted"])

            self._header_cache = _hc
        except Exception:
            pass
        self.root.after(4000, self._update_header_info)

    # ── PAINEL DE CONFIGURAÇÃO (abas) ─────────────────────────────────────────

    def _build_config_panel(self, parent):
        c = self.colors
        self.notebook = ttk.Notebook(parent)
        self.notebook.pack(fill="both", expand=True, padx=4, pady=4)

        # ── Aba 1: Conexão ────────────────────────────────────────────────────
        tab_conn = ttk.Frame(self.notebook, padding=15)
        self.notebook.add(tab_conn, text=" 🔌 Conexão ")

        def _lbl(parent, text, row, col, **kw):
            ttk.Label(parent, text=text, **kw).grid(row=row, column=col, sticky="w", pady=3)

        # ── Seletor de Corretora ──────────────────────────────────────────────
        _lbl(tab_conn, "Corretora:", 0, 0)
        self.combo_broker = ttk.Combobox(
            tab_conn, values=["IQ Option", "Avalon"], width=14, state="readonly")
        self.combo_broker.set(self.user_config.get("broker", "IQ Option"))
        self.combo_broker.grid(row=0, column=1, sticky="w", padx=8, pady=3)
        self.input_widgets.append(self.combo_broker)

        ttk.Separator(tab_conn, orient='horizontal').grid(
            row=1, column=0, columnspan=3, sticky="ew", pady=(4, 6))

        # ── Label dinâmico do email (muda conforme corretora) ─────────────────
        self._lbl_email_var = tk.StringVar(
            value=self._email_label_for(self.user_config.get("broker", "IQ Option")))
        _lbl_email = ttk.Label(tab_conn, textvariable=self._lbl_email_var)
        _lbl_email.grid(row=2, column=0, sticky="w", pady=3)

        def _on_broker_change(event=None):
            broker = self.combo_broker.get()
            self._lbl_email_var.set(self._email_label_for(broker))

        self.combo_broker.bind("<<ComboboxSelected>>", _on_broker_change)

        _email_frame = tk.Frame(tab_conn, bg=c["bg_card"])
        _email_frame.grid(row=2, column=1, columnspan=2, sticky="ew", padx=8, pady=3)
        _email_frame.columnconfigure(0, weight=1)
        self.entry_email = ttk.Entry(_email_frame, width=24, show="●")
        self.entry_email.insert(0, self.user_config.get("email", ""))
        self.entry_email.grid(row=0, column=0, sticky="ew")
        self._email_hidden = True

        def _toggle_email():
            self._email_hidden = not self._email_hidden
            self.entry_email.config(show="●" if self._email_hidden else "")
            _btn_show_email.config(text="👁" if self._email_hidden else "🙈")
        _btn_show_email = tk.Button(_email_frame, text="👁", bg=c["bg_lighter"],
                                     fg=c["text_muted"], relief="flat", cursor="hand2",
                                     font=("Segoe UI", 10), padx=4,
                                     command=_toggle_email)
        _btn_show_email.grid(row=0, column=1, padx=(4, 0))
        self.input_widgets.append(self.entry_email)

        _lbl(tab_conn, "Senha:", 3, 0)
        _pass_frame = tk.Frame(tab_conn, bg=c["bg_card"])
        _pass_frame.grid(row=3, column=1, columnspan=2, sticky="ew", padx=8, pady=3)
        _pass_frame.columnconfigure(0, weight=1)
        self.entry_pass = ttk.Entry(_pass_frame, width=24, show="●")
        self.entry_pass.insert(0, self.user_config.get("password", ""))
        self.entry_pass.grid(row=0, column=0, sticky="ew")
        self._pass_hidden = True

        def _toggle_pass():
            self._pass_hidden = not self._pass_hidden
            self.entry_pass.config(show="●" if self._pass_hidden else "")
            _btn_show_pass.config(text="👁" if self._pass_hidden else "🙈")
        _btn_show_pass = tk.Button(_pass_frame, text="👁", bg=c["bg_lighter"],
                                    fg=c["text_muted"], relief="flat", cursor="hand2",
                                    font=("Segoe UI", 10), padx=4,
                                    command=_toggle_pass)
        _btn_show_pass.grid(row=0, column=1, padx=(4, 0))
        self.input_widgets.append(self.entry_pass)

        _lbl(tab_conn, "Conta:", 4, 0)
        self.combo_account = ttk.Combobox(tab_conn, values=["PRACTICE", "REAL"], width=14, state="readonly")
        self.combo_account.set(self.user_config.get("account_type", "PRACTICE"))
        self.combo_account.grid(row=4, column=1, sticky="w", padx=8, pady=3)
        self.input_widgets.append(self.combo_account)

        ttk.Separator(tab_conn, orient='horizontal').grid(row=5, column=0, columnspan=3,
                                                           sticky="ew", pady=8)
        _lbl(tab_conn, "Telegram Token:", 6, 0)
        self.entry_tg_token = ttk.Entry(tab_conn, width=30)
        # suporta tanto tg_token (novo) quanto telegram_token (legado)
        tg_tok_val = self.user_config.get("tg_token") or self.user_config.get("telegram_token", "")
        self.entry_tg_token.insert(0, tg_tok_val)
        self.entry_tg_token.grid(row=6, column=1, columnspan=2, sticky="ew", padx=8, pady=3)
        self.input_widgets.append(self.entry_tg_token)

        _lbl(tab_conn, "Chat ID:", 7, 0)
        self.entry_tg_chat = ttk.Entry(tab_conn, width=20)
        tg_chat_val = self.user_config.get("tg_chat_id") or self.user_config.get("telegram_chat_id", "")
        self.entry_tg_chat.insert(0, tg_chat_val)
        self.entry_tg_chat.grid(row=7, column=1, sticky="w", padx=8, pady=3)
        self.input_widgets.append(self.entry_tg_chat)

        _chk_rc = ttk.Checkbutton(tab_conn, text="📡 Controle Remoto via Telegram",
                        variable=self.use_remote_control)
        _chk_rc.grid(row=8, column=0, columnspan=3, sticky="w", pady=4)
        self.lockable_widgets.append(_chk_rc)

        _chk_entry_chart = ttk.Checkbutton(
            tab_conn, text="🖼️ Enviar Print da Entrada (espelho da aba Ao Vivo)",
            variable=self.send_entry_chart)
        _chk_entry_chart.grid(row=9, column=0, columnspan=3, sticky="w", pady=4)
        self.lockable_widgets.append(_chk_entry_chart)

        _chk_mute_sys = ttk.Checkbutton(
            tab_conn,
            text="🔕 Silenciar mensagens de sistema (congelado / reconectado)",
            variable=self.mute_system_alerts)
        _chk_mute_sys.grid(row=10, column=0, columnspan=3, sticky="w", pady=4)
        self.lockable_widgets.append(_chk_mute_sys)

        ttk.Separator(tab_conn, orient='horizontal').grid(row=11, column=0, columnspan=3,
                                                           sticky="ew", pady=8)
        # Ntfy.sh — tópico de notificações push
        _lbl(tab_conn, "📲 Ntfy Tópico:", 12, 0)
        self.entry_ntfy_topic = ttk.Entry(tab_conn, width=18)
        self.entry_ntfy_topic.insert(0, self.user_config.get("ntfy_topic", ""))
        self.entry_ntfy_topic.grid(row=12, column=1, sticky="w", padx=8, pady=3)
        self.input_widgets.append(self.entry_ntfy_topic)

        ttk.Button(tab_conn, text="🔔 Testar",
                   command=self._test_ntfy).grid(
                       row=12, column=2, sticky="w", padx=(0, 4), pady=3)

        self.btn_connect = ttk.Button(tab_conn, text="🔌  CONECTAR",
                                       style="Accent.TButton",
                                       command=self.start_login)
        self.btn_connect.grid(row=13, column=0, columnspan=3, sticky="ew", pady=(10, 4), ipady=6)

        # ── Aba 2: Estratégia ─────────────────────────────────────────────────
        tab_strat = ttk.Frame(self.notebook, padding=15)
        self.notebook.add(tab_strat, text=" 🧠 Estratégia ")

        _lbl(tab_strat, "Timeframe:", 0, 0)
        self.combo_timeframe = ttk.Combobox(tab_strat,
            values=["Blitz 30s ⚡", "1 min (60s)", "3 min (180s)", "5 min (300s)", "10 min (600s)", "15 min (900s)"], width=16, state="readonly")
        self.combo_timeframe.set(self.user_config.get("timeframe", "1 min (60s)"))
        self.combo_timeframe.grid(row=0, column=1, sticky="w", padx=8, pady=3)
        self.input_widgets.append(self.combo_timeframe)

        _lbl(tab_strat, "Estratégia:", 1, 0)
        strategies_list = [
            # ── Clássicas de Velas ────────────────────────────────────────────
            "MHI (Minoria)", "Alternada", "Pares de Velas",
            "Padrão 23 (Reversão 2)", "Padrão 32 (Reversão 3)", "Torre Gêmea (Engolfo)",
            "3 Mosqueteiros (Tendência 3)",
            "Tsunami (Aceleração)", "O Ninho (Harami/Inside Bar)", "Exaustão (Reversão 5)",
            "Leque de Médias (Rei das Binárias)",
            "Momentum (Vela de Força)", "Escalada (Tendência Contínua)",
            "Correnteza (Fluxo de Tendência M5)",
            "Catalogador de Padrões (Velas Históricas)",
            "Lógica de Preço (Price Logic)", "Sequência Fibonacci",
            # ── Indicadores Técnicos ──────────────────────────────────────────
            "RSI Extremo", "MACD Cruzamento", "Bollinger Reversal", "EMA Cross",
            "Estocástico (Cruzamento)", "Parabolic SAR (Tendência)", "Ichimoku",
            # ── Estratégias Avançadas ─────────────────────────────────────────
            "Fractal Pulse (Quebra de Liquidez)",
            "Z-Score Reversal (Reversão Estatística)",
            "Bollinger Squeeze (Explosão de Volatilidade)",
            "Vórtex (Confluência 3-em-1)",
            "Dupla Confirmação (RSI+MACD)", "Gravidade (Retorno à Média)",
            "Relógio (Alternância Cíclica)", "Diamante (Reversão de Amplitude)",
            "Pressão de Mercado (CPI)", "Ondas Micro (Elliott 5)",
            "Âncora Psicológica (Price Magnet)",
            "Surf da Tendência (Streak Pura 4)",
            # ── Novas Estratégias ─────────────────────────────────────────────
            "Corpo no Extremo (Kangaroo)",
            "Pressão Acumulada (Score)",
            "Escada Reversa (Fade Out)",
            "Desequilíbrio 7-3 (Distorção)",
            "Dupla Sombra (Shadow Battle)",
            "ATLAS OTC MATRIX",
            "PRISMA (Regime Adaptativo Multi-Camada)",
            "Fluxo de Velas (Força Maior x Força Atual)",
            "Exaustão Estatística (Fade do Spike Sintético)",
            "Pullback de Zona (Rompimento + Retest)",
            "Perda de Fluidez (M15 x M1)",
            "Suporte e Resistência (Reversão + Rompimento)",
            "Reversão MAGNATA (S/R + Bollinger)",
            "T5 (Martelo/Estrela Cadente + SMA50)",
            "OTR (Onda-Zona Dow — Paulinho Lima)",
            "Fibo + Estocástico (Pullback Institucional)",
            "Confluência Tripla (EMA + RSI + Engolfo)",
            "Setup Primeiro Movimento",
            "Tripla Confluência (Bollinger + RSI + MFI)",
            "Bollinger 3 Desvios (Exaustão + Price Action)",
            # ── FIT / SEAL ────────────────────────────────────────────────────
            "FIT (@fitrader)", "FIT V2 (@fitrader)", "SEAL",
            # ── HYDRA OTC — Anti-Armadilha ────────────────────────────────────
            "HYDRA OTC (Anti-Armadilha)",
            # ── HYDRA OTC V2 — Anti-Manipulação por Sobrevivência ─────────────
            "HYDRA OTC V2 (Anti-Manipulação)",
            # ── HYDRA OTC V3 — IA Anti-Algoritmo ──────────────────────────────
            "HYDRA OTC V3 (IA Anti-Algoritmo)",
        ]
        self.combo_strategy = ttk.Combobox(tab_strat, values=strategies_list, width=26, state="readonly")
        self.combo_strategy.set(self.user_config.get("strategy", "MHI (Minoria)"))
        self.combo_strategy.grid(row=1, column=1, columnspan=2, sticky="w", padx=8, pady=3)
        self.combo_strategy.bind("<<ComboboxSelected>>", self._on_strategy_change)
        self.input_widgets.append(self.combo_strategy)

        # ── Painel FIT (oculto por padrão, aparece ao selecionar FIT) ─────────
        self.f_fit_frame = tk.Frame(tab_strat, bg=c["bg_card"], padx=8, pady=6,
                                     relief="solid", bd=1)
        tk.Label(self.f_fit_frame, text="⚙️ Parâmetros FIT (@fitrader)",
                 bg=c["bg_card"], fg=c["primary"],
                 font=("Segoe UI", 9, "bold")).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 4))

        fit_fields = [
            ("SMA Rápida:", "fit_ma_fast",  "1",  "entry_fit_fast"),
            ("SMA Lenta:",  "fit_ma_slow",  "34", "entry_fit_slow"),
            ("WMA Sinal:",  "fit_signal",   "5",  "entry_fit_signal"),
        ]
        for i, (lbl_txt, key, default, attr) in enumerate(fit_fields):
            tk.Label(self.f_fit_frame, text=lbl_txt, bg=c["bg_card"],
                     fg=c["text_main"], font=("Segoe UI", 9)).grid(
                row=i+1, column=0, sticky="w", padx=(0, 4), pady=1)
            e = ttk.Entry(self.f_fit_frame, width=6)
            e.insert(0, self.user_config.get(key, default))
            e.grid(row=i+1, column=1, sticky="w", pady=1)
            setattr(self, attr, e)
            self.input_widgets.append(e)

        tk.Label(self.f_fit_frame,
                 text="Mín. velas: max(lenta,sinal)+sinal+2",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7)).grid(row=4, column=0, columnspan=4, sticky="w", pady=(3, 0))

        # ── Painel FIT V2 (oculto por padrão, aparece ao selecionar FIT V2) ──
        self.f_fit2_frame = tk.Frame(tab_strat, bg=c["bg_card"], padx=8, pady=6,
                                      relief="solid", bd=1)
        tk.Label(self.f_fit2_frame, text="⚙️ Parâmetros FIT V2 (@fitrader)",
                 bg=c["bg_card"], fg=c["primary"],
                 font=("Segoe UI", 9, "bold")).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 4))

        fit2_fields = [
            ("SMA Rápida:",    "fit2_ma_fast",    "1",    "entry_fit2_fast"),
            ("SMA Lenta:",     "fit2_ma_slow",    "34",   "entry_fit2_slow"),
            ("WMA Sinal:",     "fit2_signal",     "5",    "entry_fit2_signal"),
            ("EMA Tendência:", "fit2_trend",      "100",  "entry_fit2_trend"),
            ("Barras Slope:",  "fit2_slope_bars", "5",    "entry_fit2_slope"),
            ("Força Mín.:",    "fit2_strength",   "0.30", "entry_fit2_strength"),
        ]
        for i, (lbl_txt, key, default, attr) in enumerate(fit2_fields):
            col_lbl = (i % 2) * 2
            col_ent = col_lbl + 1
            row_n   = (i // 2) + 1
            tk.Label(self.f_fit2_frame, text=lbl_txt, bg=c["bg_card"],
                     fg=c["text_main"], font=("Segoe UI", 9)).grid(
                row=row_n, column=col_lbl, sticky="w", padx=(0 if col_lbl == 0 else 8, 4), pady=1)
            e = ttk.Entry(self.f_fit2_frame, width=6)
            e.insert(0, self.user_config.get(key, default))
            e.grid(row=row_n, column=col_ent, sticky="w", pady=1)
            setattr(self, attr, e)
            self.input_widgets.append(e)

        tk.Label(self.f_fit2_frame,
                 text="Mín. velas: max(lenta,EMA)+2 = 102  |  Força: % média do gap (0.30 = 30%)",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7)).grid(row=4, column=0, columnspan=4, sticky="w", pady=(3, 0))

        # ── Painel SEAL (oculto por padrão, aparece ao selecionar SEAL) ──────
        self.f_seal_frame = tk.Frame(tab_strat, bg=c["bg_card"], padx=8, pady=6,
                                      relief="solid", bd=1)
        tk.Label(self.f_seal_frame, text="⚙️ Parâmetros SEAL",
                 bg=c["bg_card"], fg=c["primary"],
                 font=("Segoe UI", 9, "bold")).grid(row=0, column=0, columnspan=6, sticky="w", pady=(0, 4))

        # Linha 1: MA Fast | MA Slow | MA Trend | Tipo MA
        seal_num_fields = [
            ("MA Rápida:",   "seal_ma_fast_period",  "5",   "entry_seal_fast"),
            ("MA Lenta:",    "seal_ma_slow_period",  "8",   "entry_seal_slow"),
            ("MA Tendência:","seal_ma_trend_period",  "100", "entry_seal_trend"),
        ]
        for col, (lbl_txt, key, default, attr) in enumerate(seal_num_fields):
            tk.Label(self.f_seal_frame, text=lbl_txt, bg=c["bg_card"],
                     fg=c["text_main"], font=("Segoe UI", 9)).grid(row=1, column=col*2, sticky="e", padx=(4,2), pady=2)
            e = ttk.Entry(self.f_seal_frame, width=5)
            e.insert(0, self.user_config.get(key, default))
            e.grid(row=1, column=col*2+1, sticky="w", pady=2)
            setattr(self, attr, e)
            self.input_widgets.append(e)

        # Linha 2: Tipo MA | Sync | Filtro | Período sinal
        tk.Label(self.f_seal_frame, text="Tipo MA:", bg=c["bg_card"],
                 fg=c["text_main"], font=("Segoe UI", 9)).grid(row=2, column=0, sticky="e", padx=(4,2), pady=2)
        self.combo_seal_avg = ttk.Combobox(self.f_seal_frame, values=["SMA (1)", "EMA (2)"], width=8, state="readonly")
        self.combo_seal_avg.set("EMA (2)" if str(self.user_config.get("seal_ma_avg","2")) == "2" else "SMA (1)")
        self.combo_seal_avg.grid(row=2, column=1, sticky="w", pady=2)
        self.input_widgets.append(self.combo_seal_avg)

        seal_res_fields = [
            ("Sync (s):",   "seal_sync_resolution",   "300", "entry_seal_sync"),
            ("Filtro (s):", "seal_filter_resolution",  "300", "entry_seal_filt"),
            ("Sinal MACD:", "seal_signal_period",       "5",  "entry_seal_sigp"),
        ]
        for col, (lbl_txt, key, default, attr) in enumerate(seal_res_fields):
            tk.Label(self.f_seal_frame, text=lbl_txt, bg=c["bg_card"],
                     fg=c["text_main"], font=("Segoe UI", 9)).grid(row=2, column=(col+1)*2, sticky="e", padx=(4,2), pady=2)
            e = ttk.Entry(self.f_seal_frame, width=5)
            e.insert(0, self.user_config.get(key, default))
            e.grid(row=2, column=(col+1)*2+1, sticky="w", pady=2)
            setattr(self, attr, e)
            self.input_widgets.append(e)

        # Linha 3: Opcionais (checkboxes)
        tk.Label(self.f_seal_frame, text="Sinais opcionais:", bg=c["bg_card"],
                 fg=c["text_main"], font=("Segoe UI", 9, "bold")).grid(row=3, column=0, columnspan=2, sticky="w", padx=4, pady=(6,2))

        def _bool_from_cfg(key, default="N"):
            val = str(self.user_config.get(key, default)).upper()
            return val in ("S","SIM","Y","YES","TRUE","1")

        import tkinter as _tk2
        self.seal_use_eng_ma   = _tk2.BooleanVar(value=_bool_from_cfg("seal_use_engulfing_ma_aligned"))
        self.seal_use_macd_x   = _tk2.BooleanVar(value=_bool_from_cfg("seal_use_macd_cross"))
        self.seal_use_macd_z   = _tk2.BooleanVar(value=_bool_from_cfg("seal_use_macd_zero"))
        self.seal_use_hist_z   = _tk2.BooleanVar(value=_bool_from_cfg("seal_use_histo_zero"))

        seal_chk_defs = [
            ("Engulfing + MAs alinhadas", self.seal_use_eng_ma,  3, 0),
            ("MACD × Linha de Sinal",     self.seal_use_macd_x,  3, 3),
            ("MACD × Zero",               self.seal_use_macd_z,  4, 0),
            ("Histograma × Zero",         self.seal_use_hist_z,  4, 3),
        ]
        for chk_txt, var, row, col in seal_chk_defs:
            chk = ttk.Checkbutton(self.f_seal_frame, text=chk_txt, variable=var)
            chk.grid(row=row, column=col, columnspan=3, sticky="w", padx=4, pady=1)
            self.input_widgets.append(chk)
            self.lockable_widgets.append(chk)

        tk.Label(self.f_seal_frame,
                 text="Sinais principais (Setas sync + Double Engulfing) sempre ativos. "
                      "Opcionais aumentam frequência.",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7)).grid(row=5, column=0, columnspan=6, sticky="w", padx=4, pady=(4,0))

        # ── Painel HYDRA OTC V2 (oculto por padrão) ──────────────────────────
        # FIX #2: parâmetros editáveis na UI (antes ficavam só no running_config).
        self.f_hydra_v2_frame = tk.Frame(tab_strat, bg=c["bg_card"], padx=8, pady=6,
                                          relief="solid", bd=1)
        tk.Label(self.f_hydra_v2_frame, text="⚔️ Parâmetros HYDRA OTC V2 (Anti-Manipulação)",
                 bg=c["bg_card"], fg=c["primary"],
                 font=("Segoe UI", 9, "bold")).grid(row=0, column=0, columnspan=6, sticky="w", pady=(0, 4))

        # Linha 1 — payout mínimo, margem, max loss streak por ativo, quarentena
        hv2_num_line1 = [
            ("Payout mín. %:",    "hydra_v2_min_payout",             "85", "entry_hv2_min_payout"),
            ("Margem segur. %:",  "hydra_v2_safety_margin",          "7",  "entry_hv2_margin"),
            ("Max loss/ativo:",   "hydra_v2_asset_max_loss_streak",  "3",  "entry_hv2_maxloss"),
        ]
        for col, (lbl_txt, key, default, attr) in enumerate(hv2_num_line1):
            tk.Label(self.f_hydra_v2_frame, text=lbl_txt, bg=c["bg_card"],
                     fg=c["text_main"], font=("Segoe UI", 9)).grid(
                row=1, column=col*2, sticky="e", padx=(4,2), pady=2)
            e = ttk.Entry(self.f_hydra_v2_frame, width=5)
            e.insert(0, str(self.user_config.get(key, default)))
            e.grid(row=1, column=col*2+1, sticky="w", pady=2)
            setattr(self, attr, e)
            self.input_widgets.append(e)

        # Linha 2 — quarentena min, mín sinais para avaliar, WR mín do ativo
        hv2_num_line2 = [
            ("Quarentena (min):",     "hydra_v2_quarantine_min",      "20", "entry_hv2_quar"),
            ("Mín sinais p/ aval.:",  "hydra_v2_min_signals_eval",    "10", "entry_hv2_minsigs"),
            ("WR mín ativo %:",       "hydra_v2_min_asset_wr_pct",    "0",  "entry_hv2_minwr"),
        ]
        for col, (lbl_txt, key, default, attr) in enumerate(hv2_num_line2):
            tk.Label(self.f_hydra_v2_frame, text=lbl_txt, bg=c["bg_card"],
                     fg=c["text_main"], font=("Segoe UI", 9)).grid(
                row=2, column=col*2, sticky="e", padx=(4,2), pady=2)
            e = ttk.Entry(self.f_hydra_v2_frame, width=5)
            e.insert(0, str(self.user_config.get(key, default)))
            e.grid(row=2, column=col*2+1, sticky="w", pady=2)
            setattr(self, attr, e)
            self.input_widgets.append(e)

        # Linha 3 — Modo Shadow + Mesma direção
        tk.Label(self.f_hydra_v2_frame, text="Modo Shadow:", bg=c["bg_card"],
                 fg=c["text_main"], font=("Segoe UI", 9)).grid(
            row=3, column=0, sticky="e", padx=(4,2), pady=2)
        self.combo_hv2_shadow_mode = ttk.Combobox(
            self.f_hydra_v2_frame,
            values=["confirmativo", "anti_armadilha", "anti_armadilha_conservador"],
            width=22, state="readonly")
        self.combo_hv2_shadow_mode.set(
            self.user_config.get("hydra_v2_shadow_mode", "confirmativo"))
        self.combo_hv2_shadow_mode.grid(row=3, column=1, sticky="w", pady=2)
        self.input_widgets.append(self.combo_hv2_shadow_mode)

        # FIX #2 + #5: novos campos
        tk.Label(self.f_hydra_v2_frame, text="Max ativos/scan:", bg=c["bg_card"],
                 fg=c["text_main"], font=("Segoe UI", 9)).grid(
            row=3, column=2, sticky="e", padx=(4,2), pady=2)
        self.entry_hv2_maxscan = ttk.Entry(self.f_hydra_v2_frame, width=5)
        self.entry_hv2_maxscan.insert(0, str(self.user_config.get("max_assets_per_scan", "25")))
        self.entry_hv2_maxscan.grid(row=3, column=3, sticky="w", pady=2)
        self.input_widgets.append(self.entry_hv2_maxscan)

        tk.Label(self.f_hydra_v2_frame, text="Score mín. s/Shadow %:", bg=c["bg_card"],
                 fg=c["text_main"], font=("Segoe UI", 9)).grid(
            row=3, column=4, sticky="e", padx=(4,2), pady=2)
        self.entry_hv2_minnoscore = ttk.Entry(self.f_hydra_v2_frame, width=5)
        _hv2_no_shadow_score = str(self.user_config.get("hydra_v2_min_score_no_shadow", "80"))
        self.entry_hv2_minnoscore.insert(0, _hv2_no_shadow_score)
        self.entry_hv2_minnoscore.grid(row=3, column=5, sticky="w", pady=2)
        self.input_widgets.append(self.entry_hv2_minnoscore)

        # Linha 4 - IA Cerebro preditiva
        hv2_brain_line = [
            ("Risco max IA:", "hydra_v2_brain_max_risk", "72", "entry_hv2_brain_max"),
            ("Cautela IA:", "hydra_v2_brain_caution_risk", "55", "entry_hv2_brain_caution"),
            ("Margem caut. %:", "hydra_v2_brain_caution_margin", "8", "entry_hv2_brain_margin"),
        ]
        for col, (lbl_txt, key, default, attr) in enumerate(hv2_brain_line):
            tk.Label(self.f_hydra_v2_frame, text=lbl_txt, bg=c["bg_card"],
                     fg=c["text_main"], font=("Segoe UI", 9)).grid(
                row=4, column=col*2, sticky="e", padx=(4,2), pady=2)
            e = ttk.Entry(self.f_hydra_v2_frame, width=5)
            e.insert(0, str(self.user_config.get(key, default)))
            e.grid(row=4, column=col*2+1, sticky="w", pady=2)
            setattr(self, attr, e)
            self.input_widgets.append(e)

        # Linha 5 - Backtest seletor de ativos HYDRA V2
        hv2_bt_line = [
            ("Velas BT:", "hydra_v2_bt_candles", "100", "entry_hv2_bt_candles"),
            ("WR min BT %:", "hydra_v2_bt_min_wr", "60", "entry_hv2_bt_minwr"),
            ("Min sinais BT:", "hydra_v2_bt_min_ops", "3", "entry_hv2_bt_minops"),
        ]
        for col, (lbl_txt, key, default, attr) in enumerate(hv2_bt_line):
            tk.Label(self.f_hydra_v2_frame, text=lbl_txt, bg=c["bg_card"],
                     fg=c["text_main"], font=("Segoe UI", 9)).grid(
                row=5, column=col*2, sticky="e", padx=(4,2), pady=2)
            e = ttk.Entry(self.f_hydra_v2_frame, width=5)
            e.insert(0, str(self.user_config.get(key, default)))
            e.grid(row=5, column=col*2+1, sticky="w", pady=2)
            setattr(self, attr, e)
            self.input_widgets.append(e)

        # Linha 6 - Backtest dinamico HYDRA V2
        hv2_dyn_line = [
            ("Rebal. ops:", "hydra_v2_bt_rebalance_ops", "10", "entry_hv2_bt_rebal_ops"),
            ("Trocar piores:", "hydra_v2_bt_replace_worst", "3", "entry_hv2_bt_replace"),
            ("Min ops ativo:", "hydra_v2_bt_dynamic_min_ops", "2", "entry_hv2_bt_dyn_minops"),
        ]
        for col, (lbl_txt, key, default, attr) in enumerate(hv2_dyn_line):
            tk.Label(self.f_hydra_v2_frame, text=lbl_txt, bg=c["bg_card"],
                     fg=c["text_main"], font=("Segoe UI", 9)).grid(
                row=6, column=col*2, sticky="e", padx=(4,2), pady=2)
            e = ttk.Entry(self.f_hydra_v2_frame, width=5)
            e.insert(0, str(self.user_config.get(key, default)))
            e.grid(row=6, column=col*2+1, sticky="w", pady=2)
            setattr(self, attr, e)
            self.input_widgets.append(e)

        # Linha 7 - Guardiao global HYDRA V2
        hv2_guard_line = [
            ("Pausa loss:", "hydra_v2_global_loss_streak_pause", "3", "entry_hv2_guard_losses"),
            ("Janela WR:", "hydra_v2_global_wr_window", "10", "entry_hv2_guard_window"),
            ("WR min glob %:", "hydra_v2_global_min_wr", "45", "entry_hv2_guard_wr"),
            ("Pausa min:", "hydra_v2_global_pause_min", "8", "entry_hv2_guard_pause"),
        ]
        for col, (lbl_txt, key, default, attr) in enumerate(hv2_guard_line):
            tk.Label(self.f_hydra_v2_frame, text=lbl_txt, bg=c["bg_card"],
                     fg=c["text_main"], font=("Segoe UI", 9)).grid(
                row=7, column=col*2, sticky="e", padx=(4,2), pady=2)
            e = ttk.Entry(self.f_hydra_v2_frame, width=5)
            e.insert(0, str(self.user_config.get(key, default)))
            e.grid(row=7, column=col*2+1, sticky="w", pady=2)
            setattr(self, attr, e)
            self.input_widgets.append(e)

        # Linha 8+ — Checkboxes de comportamento
        import tkinter as _tk_hv2
        self.var_hv2_block_lateral    = _tk_hv2.BooleanVar(
            value=bool(self.user_config.get("hydra_v2_block_lateral", True)))
        self.var_hv2_block_hostile    = _tk_hv2.BooleanVar(
            value=bool(self.user_config.get("hydra_v2_block_hostile", True)))
        self.var_hv2_use_shadow       = _tk_hv2.BooleanVar(
            value=bool(self.user_config.get("hydra_v2_use_shadow", True)))
        self.var_hv2_shadow_same_dir  = _tk_hv2.BooleanVar(
            value=bool(self.user_config.get("hydra_v2_shadow_same_direction", True)))
        self.var_hv2_brain_enabled    = _tk_hv2.BooleanVar(
            value=bool(self.user_config.get("hydra_v2_brain_enabled", True)))
        self.var_hv2_bt_limiter       = _tk_hv2.BooleanVar(
            value=bool(self.user_config.get("hydra_v2_bt_limiter_enabled", False)))
        self.var_hv2_bt_dynamic       = _tk_hv2.BooleanVar(
            value=bool(self.user_config.get("hydra_v2_bt_dynamic_enabled", False)))
        self.var_hv2_global_guard     = _tk_hv2.BooleanVar(
            value=bool(self.user_config.get("hydra_v2_global_guard_enabled", True)))
        self.var_hv2_ico_strict       = _tk_hv2.BooleanVar(
            value=bool(self.user_config.get("hydra_v2_ico_strict_personality", True)))
        self.var_hv2_vwlr_enabled     = _tk_hv2.BooleanVar(
            value=bool(self.user_config.get("hydra_v2_vwlr_enabled", True)))

        hv2_chk_defs = [
            ("Bloquear regime LATERAL",            self.var_hv2_block_lateral,   8, 0),
            ("Bloquear radar HOSTIL",              self.var_hv2_block_hostile,   8, 3),
            ("Usar Shadow Mode (entrada virtual)", self.var_hv2_use_shadow,      9, 0),
            ("Shadow exige MESMA direção",         self.var_hv2_shadow_same_dir, 9, 3),
            ("IA Cerebro anti-manipulacao",        self.var_hv2_brain_enabled,   10, 0),
            ("Backtest seleciona ativos",          self.var_hv2_bt_limiter,      10, 3),
            ("Backtest dinamico",                  self.var_hv2_bt_dynamic,      11, 0),
            ("Guardiao global HYDRA",              self.var_hv2_global_guard,    11, 3),
            ("ICO estrito para HYDRA",             self.var_hv2_ico_strict,      12, 0),
            ("Detector win-virtual",               self.var_hv2_vwlr_enabled,    12, 3),
        ]
        for chk_txt, var, row, col in hv2_chk_defs:
            chk = ttk.Checkbutton(self.f_hydra_v2_frame, text=chk_txt, variable=var)
            chk.grid(row=row, column=col, columnspan=3, sticky="w", padx=4, pady=1)
            self.input_widgets.append(chk)
            self.lockable_widgets.append(chk)

        # Status ao vivo (atualizado via msg "hydra_v2_status")
        self.lbl_hydra_v2_status = tk.Label(
            self.f_hydra_v2_frame,
            text="🛡️ HYDRA V2 — aguardando início...",
            bg=c["bg_card"], fg=c["secondary"],
            font=("Segoe UI", 8, "bold"),
            anchor="w", justify="left", wraplength=520)
        self.lbl_hydra_v2_status.grid(row=13, column=0, columnspan=8, sticky="ew",
                                       padx=4, pady=(8, 2))

        tk.Label(self.f_hydra_v2_frame,
                 text="Filosofia: não tentar ganhar do algoritmo em todos os candles. "
                      "Fazer o algoritmo provar que está em regime operável.",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).grid(
            row=14, column=0, columnspan=8, sticky="w", padx=4, pady=(2, 0))

        # ── Painel HYDRA OTC V3 (oculto por padrão) ──────────────────────────
        self.f_hydra_v3_frame = tk.Frame(tab_strat, bg=c["bg_card"], padx=8, pady=6,
                                          relief="solid", bd=1)
        tk.Label(self.f_hydra_v3_frame, text="🧠 Parâmetros HYDRA OTC V3 (IA Anti-Algoritmo)",
                 bg=c["bg_card"], fg=c["primary"],
                 font=("Segoe UI", 9, "bold")).grid(row=0, column=0, columnspan=6, sticky="w", pady=(0, 4))

        # Linha 1 — payout mínimo, gap de score mínimo, score hostil mínimo
        hv3_num_line1 = [
            ("Payout mín. %:",      "hydra_v3_min_payout",              "82", "entry_hv3_min_payout"),
            ("Gap score mín. %:",   "hydra_v3_min_score_gap",           "12", "entry_hv3_score_gap"),
            ("Score persona hostil:", "hydra_v3_hostile_persona_min_score", "80", "entry_hv3_hostile_score"),
        ]
        for col, (lbl_txt, key, default, attr) in enumerate(hv3_num_line1):
            tk.Label(self.f_hydra_v3_frame, text=lbl_txt, bg=c["bg_card"],
                     fg=c["text_main"], font=("Segoe UI", 9)).grid(
                row=1, column=col*2, sticky="e", padx=(4,2), pady=2)
            e = ttk.Entry(self.f_hydra_v3_frame, width=5)
            e.insert(0, str(self.user_config.get(key, default)))
            e.grid(row=1, column=col*2+1, sticky="w", pady=2)
            setattr(self, attr, e)
            self.input_widgets.append(e)

        # Linha 2 — trap risk máx, cautela após N losses, pausa
        hv3_num_line2 = [
            ("Max trap risk:",       "hydra_v3_max_trap_risk",          "55", "entry_hv3_trap_risk"),
            ("Cautela após losses:", "hydra_v3_caution_after_losses",   "2",  "entry_hv3_caution_losses"),
            ("Pausa (loss/janela):", "hydra_v3_pause_losses_in_window", "3",  "entry_hv3_pause_losses"),
        ]
        for col, (lbl_txt, key, default, attr) in enumerate(hv3_num_line2):
            tk.Label(self.f_hydra_v3_frame, text=lbl_txt, bg=c["bg_card"],
                     fg=c["text_main"], font=("Segoe UI", 9)).grid(
                row=2, column=col*2, sticky="e", padx=(4,2), pady=2)
            e = ttk.Entry(self.f_hydra_v3_frame, width=5)
            e.insert(0, str(self.user_config.get(key, default)))
            e.grid(row=2, column=col*2+1, sticky="w", pady=2)
            setattr(self, attr, e)
            self.input_widgets.append(e)

        # Linha 3 — score em cautela, score em pausa, WR mínimo ativo
        hv3_num_line3 = [
            ("Score cautela %:",   "hydra_v3_caution_min_score",  "82", "entry_hv3_caution_score"),
            ("Score pausa %:",     "hydra_v3_pause_min_score",    "95", "entry_hv3_pause_score"),
            ("WR mín. ativo %:",   "hydra_v3_min_asset_wr",       "50", "entry_hv3_min_asset_wr"),
        ]
        for col, (lbl_txt, key, default, attr) in enumerate(hv3_num_line3):
            tk.Label(self.f_hydra_v3_frame, text=lbl_txt, bg=c["bg_card"],
                     fg=c["text_main"], font=("Segoe UI", 9)).grid(
                row=3, column=col*2, sticky="e", padx=(4,2), pady=2)
            e = ttk.Entry(self.f_hydra_v3_frame, width=5)
            e.insert(0, str(self.user_config.get(key, default)))
            e.grid(row=3, column=col*2+1, sticky="w", pady=2)
            setattr(self, attr, e)
            self.input_widgets.append(e)

        # Status ao vivo (atualizado via msg "hydra_v3_status")
        self.lbl_hydra_v3_status = tk.Label(
            self.f_hydra_v3_frame,
            text="🧠 HYDRA V3.1 — aguardando início...",
            bg=c["bg_card"], fg=c["secondary"],
            font=("Segoe UI", 8, "bold"),
            anchor="w", justify="left", wraplength=520)
        self.lbl_hydra_v3_status.grid(row=4, column=0, columnspan=6, sticky="ew",
                                       padx=4, pady=(8, 2))

        tk.Label(self.f_hydra_v3_frame,
                 text="Filosofia: classificar o COMPORTAMENTO do algoritmo OTC antes de decidir CALL/PUT. "
                      "O mesmo sinal não vale a mesma coisa em todo regime.",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).grid(
            row=4, column=0, columnspan=6, sticky="w", padx=4, pady=(2, 0))

        _chk_cat = ttk.Checkbutton(tab_strat, text="🧠 IA Catalogador (Ignora seleção acima)",
                        variable=self.use_cataloger)
        _chk_cat.grid(row=2, column=0, columnspan=3, sticky="w", pady=4)
        self.lockable_widgets.append(_chk_cat)

        # ── Troca de Estratégia ───────────────────────────────────────────────
        self.f_sw_frame = tk.Frame(tab_strat, bg=c["bg_lighter"],
                                    relief="solid", bd=1)
        self.f_sw_frame.grid(row=3, column=0, columnspan=3, sticky="ew",
                             padx=0, pady=(0, 6))
        self.f_sw_frame.columnconfigure(1, weight=1)

        # Cabeçalho com checkbox ON/OFF
        _sw_header = tk.Frame(self.f_sw_frame, bg=c["bg_lighter"])
        _sw_header.grid(row=0, column=0, columnspan=3, sticky="ew", padx=6, pady=(5, 2))

        _chk_sw = ttk.Checkbutton(_sw_header,
                                   text="🔀 Troca de Estratégia",
                                   variable=self.use_strategy_switch,
                                   command=self._on_sw_toggle)
        _chk_sw.pack(side="left")
        self.lockable_widgets.append(_chk_sw)

        tk.Label(_sw_header,
                 text="Se WR < mínimo após X ops, troca para estratégia B e vice-versa",
                 bg=c["bg_lighter"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).pack(side="left", padx=(8, 0))

        # Corpo com os campos (inicialmente oculto)
        self.f_sw_body = tk.Frame(self.f_sw_frame, bg=c["bg_lighter"])
        self.f_sw_body.grid(row=1, column=0, columnspan=3, sticky="ew", padx=6, pady=(0, 6))

        # Estratégia B
        tk.Label(self.f_sw_body, text="Estratégia B:",
                 bg=c["bg_lighter"], fg=c["text_main"],
                 font=("Segoe UI", 9)).grid(row=0, column=0, sticky="w", padx=(0, 4), pady=2)

        _sw_strategies = [
            "MHI (Minoria)", "Alternada", "Padrão 23 (Reversão 2)", "Padrão 32 (Reversão 3)", "3 Mosqueteiros (Tendência 3)", "Tsunami (Aceleração)", "Torre Gêmea (Engolfo)",
            "O Ninho (Harami/Inside Bar)", "Leque de Médias (Rei das Binárias)",
            "Exaustão (Reversão 5)", "Momentum (Vela de Força)",
            "Escalada (Tendência Contínua)", "Correnteza (Fluxo de Tendência M5)",
            "Catalogador de Padrões (Velas Históricas)",
            "Lógica de Preço (Price Logic)",
            "Sequência Fibonacci", "FIT (@fitrader)",
            "FIT V2 (@fitrader)",
            "RSI Extremo", "MACD Cruzamento", "Bollinger Reversal", "EMA Cross",
            "Fractal Pulse (Quebra de Liquidez)",
            "Z-Score Reversal (Reversão Estatística)",
            "Bollinger Squeeze (Explosão de Volatilidade)",
            "Vórtex (Confluência 3-em-1)", "Dupla Confirmação (RSI+MACD)",
            "Gravidade (Retorno à Média)", "Relógio (Alternância Cíclica)",
            "Pares de Velas",
            "Estocástico (Cruzamento)", "Parabolic SAR (Tendência)", "Ichimoku",
            "Diamante (Reversão de Amplitude)", "Pressão de Mercado (CPI)",
            "Ondas Micro (Elliott 5)", "Âncora Psicológica (Price Magnet)",
            "Corpo no Extremo (Kangaroo)", "Pressão Acumulada (Score)",
            "Escada Reversa (Fade Out)", "Desequilíbrio 7-3 (Distorção)",
            "Dupla Sombra (Shadow Battle)",
            "ATLAS OTC MATRIX",
            "PRISMA (Regime Adaptativo Multi-Camada)",
            "Fluxo de Velas (Força Maior x Força Atual)",
            "Exaustão Estatística (Fade do Spike Sintético)",
            "Pullback de Zona (Rompimento + Retest)",
            "Perda de Fluidez (M15 x M1)",
            "Suporte e Resistência (Reversão + Rompimento)",
            "Reversão MAGNATA (S/R + Bollinger)",
            "T5 (Martelo/Estrela Cadente + SMA50)",
            "OTR (Onda-Zona Dow — Paulinho Lima)",
            "Fibo + Estocástico (Pullback Institucional)",
            "Confluência Tripla (EMA + RSI + Engolfo)",
            "Setup Primeiro Movimento",
            "Tripla Confluência (Bollinger + RSI + MFI)",
            "Bollinger 3 Desvios (Exaustão + Price Action)",
            "FIT (@fitrader)", "FIT V2 (@fitrader)", "SEAL",
            "HYDRA OTC (Anti-Armadilha)",
            "HYDRA OTC V2 (Anti-Manipulação)",
            "HYDRA OTC V3 (IA Anti-Algoritmo)",
        ]
        self.combo_sw_strat_b = ttk.Combobox(
            self.f_sw_body, values=_sw_strategies, width=26, state="readonly")
        self.combo_sw_strat_b.set(
            self.user_config.get("strategy_switch_b"))
        self.combo_sw_strat_b.grid(row=0, column=1, columnspan=2, sticky="w", pady=2)
        self.input_widgets.append(self.combo_sw_strat_b)
        self.lockable_widgets.append(self.combo_sw_strat_b)

        # Janela de ops + WR mínimo na mesma linha
        tk.Label(self.f_sw_body, text="Janela de ops:",
                 bg=c["bg_lighter"], fg=c["text_main"],
                 font=("Segoe UI", 9)).grid(row=1, column=0, sticky="w", padx=(0, 4), pady=2)

        self.entry_sw_ops = ttk.Entry(self.f_sw_body, width=5)
        self.entry_sw_ops.insert(0, str(self.user_config.get("strategy_switch_ops", "5")))
        self.entry_sw_ops.grid(row=1, column=1, sticky="w", pady=2)
        self.input_widgets.append(self.entry_sw_ops)
        self.lockable_widgets.append(self.entry_sw_ops)

        tk.Label(self.f_sw_body, text="  WR mínimo (%):",
                 bg=c["bg_lighter"], fg=c["text_main"],
                 font=("Segoe UI", 9)).grid(row=1, column=2, sticky="w", padx=(6, 4), pady=2)

        self.entry_sw_wr = ttk.Entry(self.f_sw_body, width=5)
        self.entry_sw_wr.insert(0, str(self.user_config.get("strategy_switch_wr", "50")))
        self.entry_sw_wr.grid(row=1, column=3, sticky="w", pady=2)
        self.input_widgets.append(self.entry_sw_wr)
        self.lockable_widgets.append(self.entry_sw_wr)

        # Status em tempo real
        self.lbl_sw_status = tk.Label(
            self.f_sw_body, text="⏸ Inativo",
            bg=c["bg_lighter"], fg=c["text_muted"],
            font=("Segoe UI", 8, "italic"))
        self.lbl_sw_status.grid(row=2, column=0, columnspan=4, sticky="w", pady=(2, 0))

        # ── Painel de Confluências & Filtros da Estratégia B ──────────────────
        # Toggle button para mostrar/ocultar
        self._sw_b_cfg_visible = tk.BooleanVar(value=bool(
            self.user_config.get("sw_b_confluences_list") or
            self.user_config.get("sw_b_use_trend_filter") or
            self.user_config.get("sw_b_use_doji_filter")))

        def _toggle_sw_b_cfg():
            if self._sw_b_cfg_panel.winfo_ismapped():
                self._sw_b_cfg_panel.grid_remove()
                self._btn_sw_b_toggle.config(text="⚙️ Confluências & Filtros da Estratégia B  ▼")
            else:
                self._sw_b_cfg_panel.grid()
                self._btn_sw_b_toggle.config(text="⚙️ Confluências & Filtros da Estratégia B  ▲")

        self._btn_sw_b_toggle = tk.Button(
            self.f_sw_body,
            text="⚙️ Confluências & Filtros da Estratégia B  " + ("▲" if self._sw_b_cfg_visible.get() else "▼"),
            bg=c["bg_lighter"], fg=c["secondary"],
            relief="flat", cursor="hand2",
            font=("Segoe UI", 8, "bold"),
            command=_toggle_sw_b_cfg, anchor="w")
        self._btn_sw_b_toggle.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(6, 1))

        # Container do painel B
        self._sw_b_cfg_panel = tk.Frame(self.f_sw_body,
                                         bg=c["bg_lighter"],
                                         relief="solid", bd=1)
        self._sw_b_cfg_panel.grid(row=4, column=0, columnspan=4, sticky="ew", pady=(0, 4))
        self._sw_b_cfg_panel.columnconfigure(0, weight=1)
        self._sw_b_cfg_panel.columnconfigure(1, weight=1)

        # Confluências da estratégia B
        tk.Label(self._sw_b_cfg_panel,
                 text="Confluências Obrigatórias (B):",
                 bg=c["bg_lighter"], fg=c["text_main"],
                 font=("Segoe UI", 8, "bold")
                 ).grid(row=0, column=0, columnspan=2, sticky="w", padx=6, pady=(5, 1))

        _sw_b_conf_frame = tk.Frame(self._sw_b_cfg_panel, bg=c["bg_lighter"])
        _sw_b_conf_frame.grid(row=1, column=0, columnspan=2, sticky="ew", padx=6, pady=(0, 3))

        _sw_b_conf_options = [
            "SMA", "EMA", "MACD", "ADX", "Ichimoku Cloud", "Heikin-Ashi Trend",
            "Pearson Correlation",
            "RSI", "Estocástico", "StochRSI", "CCI (Commodity Channel Index)", "Williams %R",
            "Bollinger Bands", "ATR (Volatilidade)", "Volatilidade Adaptativa",
            "Choppiness Index", "Choppiness Range (Reversão)", "Keltner Channel", "Safe Keltner", "Donchian",
            "PSAR", "VWAP", "Zona de Valor", "Suporte e Resistência",
            "Fractais", "Divergência RSI", "Vela de Momentum",
            "Força de Volume (CPI)", "Volume Relativo (RVOL)",
            "Regime de Volatilidade (VIX-like)",
            "Pressão de Fechamento",
            "EMA Slope (Direção da Média)",
            "Consistência Direcional",
            "Z-Score de Preço (Exaustão Estatística)",
            "Aroon (Força de Tendência)",
            "Estrutura de Mercado (Topos e Fundos)",
            "Squeeze de Volatilidade (Expansão de Bandas)",
            "Pressão Direcional Acumulada",
            "Convergência de Médias (Aceleração de Momentum)",
            "Padrão de Engolfo (Confirmação de Reversão)",
            "Envelope Percentual de Média (Canal de Preço)",
            "Rompimento de Faixa Recente (Breakout de Range)",
        ]
        self.lst_sw_b_confluence = tk.Listbox(
            _sw_b_conf_frame, selectmode="multiple", height=6,
            bg=c["bg_card"], fg="white",
            bd=0, highlightthickness=1,
            highlightbackground=c.get("border", "#333"),
            activestyle="none",
            selectbackground=c["primary"],
            selectforeground="white",
            exportselection=False)
        _sw_b_conf_sb = ttk.Scrollbar(_sw_b_conf_frame, orient="vertical",
                                       command=self.lst_sw_b_confluence.yview)
        self.lst_sw_b_confluence.configure(yscrollcommand=_sw_b_conf_sb.set)
        self.lst_sw_b_confluence.pack(side="left", fill="both", expand=True)
        _sw_b_conf_sb.pack(side="right", fill="y")

        _sw_b_saved_conf = self.user_config.get("sw_b_confluences_list", [])
        for item in _sw_b_conf_options:
            self.lst_sw_b_confluence.insert(tk.END, item)
        for i, item in enumerate(_sw_b_conf_options):
            if item in _sw_b_saved_conf:
                self.lst_sw_b_confluence.selection_set(i)
        self.input_widgets.append(self.lst_sw_b_confluence)
        self.lockable_widgets.append(self.lst_sw_b_confluence)

        # Filtros da estratégia B (dois por linha)
        tk.Label(self._sw_b_cfg_panel,
                 text="Filtros Ativos (B):",
                 bg=c["bg_lighter"], fg=c["text_main"],
                 font=("Segoe UI", 8, "bold")
                 ).grid(row=2, column=0, columnspan=2, sticky="w", padx=6, pady=(4, 1))

        _sw_b_filters = [
            ("Tendência (SMA 100)",    self.sw_b_use_trend_filter),
            ("Anti-Doji",             self.sw_b_use_doji_filter),
            ("Equilíbrio de Velas",   self.sw_b_use_balance_filter),
            ("Anti-Spike",            self.sw_b_use_spike_filter),
        ]
        for _fi, (_ftxt, _fvar) in enumerate(_sw_b_filters):
            _col = _fi % 2
            _row = 3 + (_fi // 2)
            _chkb = ttk.Checkbutton(self._sw_b_cfg_panel, text=_ftxt, variable=_fvar)
            _chkb.grid(row=_row, column=_col, sticky="w", padx=(8, 4), pady=1)
            self.lockable_widgets.append(_chkb)

        # Nota informativa
        tk.Label(self._sw_b_cfg_panel,
                 text="Se nenhuma confluência for selecionada, usa as confluências da Estratégia A.",
                 bg=c["bg_lighter"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), wraplength=380, justify="left"
                 ).grid(row=6, column=0, columnspan=2, sticky="w", padx=6, pady=(2, 5))

        # Oculta painel B se não houver configuração salva
        if not self._sw_b_cfg_visible.get():
            self._sw_b_cfg_panel.grid_remove()

        # Oculta corpo por padrão se checkbox desligado
        if not self.use_strategy_switch.get():
            self.f_sw_body.grid_remove()

        _lbl(tab_strat, "Mercado:", 4, 0)
        self.combo_market_type = ttk.Combobox(tab_strat,
            values=["Ambos", "Mercado Aberto", "Apenas OTC"], width=18, state="readonly")
        self.combo_market_type.set(self.user_config.get("market_type", "Ambos"))
        self.combo_market_type.grid(row=4, column=1, sticky="w", padx=8, pady=3)
        self.input_widgets.append(self.combo_market_type)

        _lbl(tab_strat, "Delay Entrada (s):", 5, 0)
        self.entry_delay = ttk.Entry(tab_strat, width=8)
        self.entry_delay.insert(0, self.user_config.get("entry_delay", "0.0"))
        self.entry_delay.grid(row=5, column=1, sticky="w", padx=8, pady=3)
        self.input_widgets.append(self.entry_delay)

        _chk_dur = ttk.Checkbutton(tab_strat, text="⏱️ Usar duração de sessão",
                        variable=self.use_session_duration)
        _chk_dur.grid(row=6, column=0, columnspan=2, sticky="w", pady=2)
        self.lockable_widgets.append(_chk_dur)

        _lbl(tab_strat, "Duração (min):", 7, 0)
        self.entry_duration = ttk.Entry(tab_strat, width=8)
        self.entry_duration.insert(0, self.user_config.get("session_duration", "60"))
        self.entry_duration.grid(row=7, column=1, sticky="w", padx=8, pady=3)
        self.input_widgets.append(self.entry_duration)

        # ── Melhor Sinal da Rodada ──────────────────────────────────────────
        _best_sig_frame = tk.LabelFrame(
            tab_strat, text=" 🎯 Melhor Sinal da Rodada ",
            bg=c["bg_card"], fg=c["text_main"], padx=8, pady=6)
        _best_sig_frame.grid(row=8, column=0, columnspan=2, sticky="ew", padx=4, pady=(10, 4))

        _chk_best_sig = ttk.Checkbutton(
            _best_sig_frame,
            text="🎯 Escolher o ativo com melhor score de confluência da rodada\n"
                 "(em vez de comprar o primeiro ativo que bater com a estratégia)",
            variable=self.use_best_signal_selection)
        _chk_best_sig.pack(anchor="w", pady=2)
        self.lockable_widgets.append(_chk_best_sig)

        # ── Surf da Tendência: padrões de vela extras (combo) ─────────────────
        _surf_combo_frame = tk.LabelFrame(
            tab_strat, text=" 🏄 Surf da Tendência — Padrões de Vela Extras ",
            bg=c["bg_card"], fg=c["text_main"], padx=8, pady=6)
        _surf_combo_frame.grid(row=9, column=0, columnspan=2, sticky="ew", padx=4, pady=(10, 4))

        _chk_flag = ttk.Checkbutton(
            _surf_combo_frame,
            text="🚩 Impulso-Pausa-Impulso (Flag) — aceita pausa curta antes da continuação",
            variable=self.surf_flag_pattern)
        _chk_flag.pack(anchor="w", pady=2)
        self.lockable_widgets.append(_chk_flag)

        _chk_breakout = ttk.Checkbutton(
            _surf_combo_frame,
            text="📈 Confirmação por Rompimento — exige romper a máxima/mínima recente",
            variable=self.surf_breakout_confirm)
        _chk_breakout.pack(anchor="w", pady=2)
        self.lockable_widgets.append(_chk_breakout)

        _chk_tweezer = ttk.Checkbutton(
            _surf_combo_frame,
            text="🎯 Bônus de Pinça (Tweezer) — prioriza sinais nascidos de reversão limpa",
            variable=self.surf_tweezer_bonus)
        _chk_tweezer.pack(anchor="w", pady=2)
        self.lockable_widgets.append(_chk_tweezer)

        # ── Aba 3: Filtros ────────────────────────────────────────────────────
        tab_filters = ttk.Frame(self.notebook, padding=6)
        self.notebook.add(tab_filters, text=" ⚙️ Filtros ")
        tab_filters.rowconfigure(0, weight=1)
        tab_filters.columnconfigure(0, weight=1)

        # Canvas único scrollável — coluna vertical, sem corte horizontal
        _filt_canvas = tk.Canvas(tab_filters, bg=c["bg_main"], highlightthickness=0)
        _filt_sb = ttk.Scrollbar(tab_filters, orient="vertical", command=_filt_canvas.yview)
        _filt_canvas.configure(yscrollcommand=_filt_sb.set)
        _filt_sb.grid(row=0, column=1, sticky="ns")
        _filt_canvas.grid(row=0, column=0, sticky="nsew")

        _filt_inner = tk.Frame(_filt_canvas, bg=c["bg_main"])
        _filt_win = _filt_canvas.create_window((0, 0), window=_filt_inner, anchor="nw")
        _filt_inner.bind("<Configure>", lambda e: _filt_canvas.configure(
            scrollregion=_filt_canvas.bbox("all")))
        _filt_canvas.bind("<Configure>", lambda e: _filt_canvas.itemconfig(
            _filt_win, width=e.width))
        def _mw_f(e): _filt_canvas.yview_scroll(int(-1*(e.delta/120)), "units")
        _filt_canvas.bind("<Enter>", lambda e: _filt_canvas.bind_all("<MouseWheel>", _mw_f))
        _filt_canvas.bind("<Leave>", lambda e: _filt_canvas.unbind_all("<MouseWheel>"))

        def _chk(parent, text, var, pady=3):
            r = tk.Frame(parent, bg=c["bg_card"])
            r.pack(anchor="w", fill="x", pady=pady)
            chk = ttk.Checkbutton(r, text=text, variable=var)
            chk.pack(side="left")
            self.lockable_widgets.append(chk)
            return r

        def _section(title):
            f = tk.Frame(_filt_inner, bg=c["bg_card"], padx=8, pady=6)
            f.pack(fill="x", pady=(0, 4))
            tk.Label(f, text=title, bg=c["bg_card"], fg=c["primary"],
                     font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 4))
            return f

        def _lbl(p, txt, muted=True, italic=False, wrap=380):
            font = ("Segoe UI", 7, "italic") if italic else ("Segoe UI", 8)
            fg = c["text_muted"] if muted else c["text_main"]
            tk.Label(p, text=txt, bg=c["bg_card"], fg=fg,
                     font=font, wraplength=wrap, justify="left").pack(anchor="w")

        # ── Seção 1: Filtros Gerais (2 sub-colunas) ───────────────────────────
        fc1 = _section("━ FILTROS GERAIS ━")
        _fc1L = tk.Frame(fc1, bg=c["bg_card"]); _fc1L.pack(side="left", anchor="nw", padx=(0,16))
        _fc1R = tk.Frame(fc1, bg=c["bg_card"]); _fc1R.pack(side="left", anchor="nw")

        _chk(_fc1L, "📉 Filtro Tendência (SMA 100)", self.use_trend_filter)
        _chk(_fc1L, "📊 Backtest Pré-Voo",           self.use_pre_backtest)
        _chk(_fc1L, "💲 Validar Payout na Entrada",  self.use_realtime_payout)
        _chk(_fc1L, "⏱️ Sincronia Atômica (NTP)",    self.use_atomic_clock)
        _chk(_fc1L, "🌡️ Termômetro de Mercado",      self.use_market_thermometer)
        _chk(_fc1L, "🕐 Multi-Timeframe (M1→M5)",    self.use_multi_timeframe)
        _chk(_fc1L, "Somente Tendencia Forte", self.use_strong_trend_filter)
        _lbl(_fc1L, "Exige SMA100 + DI/ADX no TF atual e EMA21 + MACD no TF maior.", italic=True)
        _stf_row = tk.Frame(_fc1L, bg=c["bg_card"])
        _stf_row.pack(anchor="w", pady=(0, 4))
        tk.Label(_stf_row, text="ADX min:", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.entry_strong_trend_adx = ttk.Entry(_stf_row, width=5)
        self.entry_strong_trend_adx.insert(0, self.user_config.get("strong_trend_adx_min", "22"))
        self.entry_strong_trend_adx.pack(side="left", padx=(6, 0))
        self.input_widgets.append(self.entry_strong_trend_adx)
        self.lockable_widgets.append(self.entry_strong_trend_adx)

        _chk(_fc1R, "🕯️ Filtro Anti-Doji",    self.use_doji_filter)
        _lbl(_fc1R, "Máx. Dojis:")
        self.entry_doji_max = ttk.Entry(_fc1R, width=5)
        self.entry_doji_max.insert(0, self.user_config.get("doji_max", "2"))
        self.entry_doji_max.pack(anchor="w", pady=(0,4))
        self.input_widgets.append(self.entry_doji_max)

        _chk(_fc1R, "⚖️ Equilíbrio de Velas", self.use_candle_balance_filter)
        _lbl(_fc1R, "Exige viés em 6/8 velas antes de entrar.", italic=True)
        tk.Frame(_fc1R, bg=c["bg_card"], height=4).pack()

        _chk(_fc1R, "⚡ Anti-Spike (Range)",  self.use_spike_filter)
        _lbl(_fc1R, "Mult. (padrão 3×):")
        self.entry_spike_mult = ttk.Entry(_fc1R, width=5)
        self.entry_spike_mult.insert(0, self.user_config.get("spike_filter_mult", "3.0"))
        self.entry_spike_mult.pack(anchor="w")
        self.input_widgets.append(self.entry_spike_mult)
        self.lockable_widgets.append(self.entry_spike_mult)
        # ── FILTRO DE QUALIDADE DE ATIVO ─────────────────────────────────
        fc_quality = _section("🏦 FILTRO DE QUALIDADE DE ATIVO")

        _fq_master_row = tk.Frame(fc_quality, bg=c["bg_card"])
        _fq_master_row.pack(anchor="w", fill="x", pady=(0, 4))
        _chk_qf_master = ttk.Checkbutton(
            _fq_master_row,
            text="🏦 Ativar Filtro de Qualidade de Ativo (recomendado)",
            variable=self.use_quality_filter,
            command=lambda: _update_qf_cats())
        _chk_qf_master.pack(side="left")
        self.lockable_widgets.append(_chk_qf_master)

        _lbl(fc_quality,
             "Bloqueia ativos de baixa qualidade antes de qualquer análise de sinal.\n"
             "Ative o filtro mestre e escolha quais categorias bloquear individualmente:",
             italic=True)

        _fq_cats_frame = tk.Frame(fc_quality, bg=c["bg_card"], padx=14)
        _fq_cats_frame.pack(anchor="w", fill="x", pady=(4, 0))
        self._qf_cat_chk_refs = []

        def _qf_row(parent, text, var, desc):
            r = tk.Frame(parent, bg=c["bg_card"])
            r.pack(anchor="w", fill="x", pady=2)
            chk = ttk.Checkbutton(r, text=text, variable=var)
            chk.pack(side="left")
            self.lockable_widgets.append(chk)
            self._qf_cat_chk_refs.append(chk)
            tk.Label(r, text=desc, bg=c["bg_card"], fg=c["text_muted"],
                     font=("Segoe UI", 7, "italic")).pack(side="left", padx=(8, 0))

        _qf_row(_fq_cats_frame,
            "🤖  Cat. A — Sintéticos (SpaceX-op, Magnificent7-op, Bitcoin/Gold-op)",
            self.qf_block_synthetic,
            "Preço fabricado pela corretora — S/R e médias sem significado real")
        _qf_row(_fq_cats_frame,
            "🌍  Cat. B — Forex ultra-exóticos (USDBRL, USDTRY, USDARS, USDMXN…)",
            self.qf_block_exotic_fx,
            "Spread alto, dominados por banco central, comportamento não-técnico")
        _qf_row(_fq_cats_frame,
            "🐕  Cat. C — Meme crypto (DOGE, SHIB, PEPE, FLOKI, BONK…)",
            self.qf_block_meme_crypto,
            "Volatilidade extrema — podem mover 20-40% em minutos")
        _qf_row(_fq_cats_frame,
            "🏛️  Cat. D — Ações americanas fora do horário NYSE (14h–21h BRT)",
            self.qf_block_us_stocks_hours,
            "Fora desse bloco o preço é sintético (NYSE está fechada)")

        def _update_qf_cats():
            _on = self.use_quality_filter.get()
            for _c in self._qf_cat_chk_refs:
                try: _c.config(state="normal" if _on else "disabled")
                except Exception: pass

        _update_qf_cats()  # aplica estado inicial
        # FIX CLOSURE-RESTORE: salva ref da closure no self para que
        # _apply_config_to_ui possa chamar sem depender de escopo local.
        self._qf_update_state_fn = _update_qf_cats

        _lbl(fc_quality,
             "💡 Se um ativo estiver na sua Whitelist pessoal, o filtro não o bloqueia.",
             italic=True)

        fc_loss_pause = _section("PAUSA POR LOSSES")
        _chk_pause = ttk.Checkbutton(
            fc_loss_pause,
            text="Pausar entradas apos X losses seguidos",
            variable=self.var_global_loss_pause)
        _chk_pause.pack(anchor="w", pady=(0, 4))
        self.lockable_widgets.append(_chk_pause)

        _f_lp = tk.Frame(fc_loss_pause, bg=c["bg_card"])
        _f_lp.pack(anchor="w")
        tk.Label(_f_lp, text="Losses:", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.entry_global_loss_pause_streak = ttk.Entry(_f_lp, width=5)
        self.entry_global_loss_pause_streak.insert(
            0, self.user_config.get("global_loss_pause_streak", "3"))
        self.entry_global_loss_pause_streak.pack(side="left", padx=(6, 14))
        tk.Label(_f_lp, text="Pausa (min):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.entry_global_loss_pause_minutes = ttk.Entry(_f_lp, width=5)
        self.entry_global_loss_pause_minutes.insert(
            0, self.user_config.get("global_loss_pause_minutes", "20"))
        self.entry_global_loss_pause_minutes.pack(side="left", padx=(6, 0))
        self.input_widgets.extend([
            self.entry_global_loss_pause_streak,
            self.entry_global_loss_pause_minutes,
        ])
        self.lockable_widgets.extend([
            self.entry_global_loss_pause_streak,
            self.entry_global_loss_pause_minutes,
        ])
        fc_living = _section("IA VIVA OTC (24H)")
        _chk_living = ttk.Checkbutton(
            fc_living,
            text="Ativar aprendizado vivo anti-padrao OTC",
            variable=self.use_living_brain)
        _chk_living.pack(anchor="w", pady=(0, 4))
        self.lockable_widgets.append(_chk_living)

        _f_lb1 = tk.Frame(fc_living, bg=c["bg_card"])
        _f_lb1.pack(anchor="w", pady=(0, 4))
        tk.Label(_f_lb1, text="Risco bloqueio:", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.entry_living_brain_block_risk = ttk.Entry(_f_lb1, width=5)
        self.entry_living_brain_block_risk.insert(
            0, self.user_config.get("living_brain_block_risk", "78"))
        self.entry_living_brain_block_risk.pack(side="left", padx=(6, 14))
        tk.Label(_f_lb1, text="Risco alerta:", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.entry_living_brain_warn_risk = ttk.Entry(_f_lb1, width=5)
        self.entry_living_brain_warn_risk.insert(
            0, self.user_config.get("living_brain_warn_risk", "62"))
        self.entry_living_brain_warn_risk.pack(side="left", padx=(6, 0))

        _f_lb2 = tk.Frame(fc_living, bg=c["bg_card"])
        _f_lb2.pack(anchor="w", pady=(0, 4))
        tk.Label(_f_lb2, text="Min ops/chave:", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.entry_living_brain_min_ops = ttk.Entry(_f_lb2, width=5)
        self.entry_living_brain_min_ops.insert(
            0, self.user_config.get("living_brain_min_ops", "3"))
        self.entry_living_brain_min_ops.pack(side="left", padx=(6, 14))
        tk.Label(_f_lb2, text="Memoria (h):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.entry_living_brain_horizon = ttk.Entry(_f_lb2, width=5)
        self.entry_living_brain_horizon.insert(
            0, self.user_config.get("living_brain_horizon_h", "24"))
        self.entry_living_brain_horizon.pack(side="left", padx=(6, 0))

        _f_lb3 = tk.Frame(fc_living, bg=c["bg_card"])
        _f_lb3.pack(anchor="w", pady=(0, 4))
        _chk_lb_shadow = ttk.Checkbutton(
            _f_lb3, text="Shadow learning", variable=self.use_living_brain_shadow)
        _chk_lb_shadow.pack(side="left", padx=(0, 12))
        _chk_lb_regime = ttk.Checkbutton(
            _f_lb3, text="Regime OTC", variable=self.use_living_brain_regime)
        _chk_lb_regime.pack(side="left", padx=(0, 12))
        _chk_lb_masa = ttk.Checkbutton(
            _f_lb3, text="Defesa Masaniello", variable=self.use_living_brain_masa_pressure)
        _chk_lb_masa.pack(side="left")
        self.lockable_widgets.extend([_chk_lb_shadow, _chk_lb_regime, _chk_lb_masa])

        _f_lb4 = tk.Frame(fc_living, bg=c["bg_card"])
        _f_lb4.pack(anchor="w", pady=(0, 4))
        tk.Label(_f_lb4, text="Pausa padrao (min):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.entry_living_brain_pattern_pause = ttk.Entry(_f_lb4, width=5)
        self.entry_living_brain_pattern_pause.insert(
            0, self.user_config.get("living_brain_pattern_pause_min", "10"))
        self.entry_living_brain_pattern_pause.pack(side="left", padx=(6, 0))
        self.input_widgets.extend([
            self.entry_living_brain_block_risk,
            self.entry_living_brain_warn_risk,
            self.entry_living_brain_min_ops,
            self.entry_living_brain_horizon,
            self.entry_living_brain_pattern_pause,
        ])
        self.lockable_widgets.extend([
            self.entry_living_brain_block_risk,
            self.entry_living_brain_warn_risk,
            self.entry_living_brain_min_ops,
            self.entry_living_brain_horizon,
            self.entry_living_brain_pattern_pause,
        ])
        _lbl(fc_living,
             "Aprende com trades reais e bloqueios virtuais. Ajusta risco por confianca estatistica, regime OTC e pressao do Masaniello. Nao inverte entradas.",
             italic=True)
        _lbl(fc_loss_pause,
             "Funciona em qualquer gerenciamento. WIN zera a sequencia; EMPATE nao conta.",
             italic=True)
        _lbl(_fc1R, "Bloqueia spike se range > N× média.", italic=True)

        # ── Seção ICO — Índice de Confiabilidade OTC ──────────────────────────
        fc_ico = _section("━ 🧠 ICO 2.0 — ÍNDICE DE CONFIABILIDADE OTC + IA DIRECIONAL ━")

        _ico_top = tk.Frame(fc_ico, bg=c["bg_card"])
        _ico_top.pack(fill="x", anchor="w")

        _chk_ico = ttk.Checkbutton(_ico_top,
                                    text="🛡️ Ativar Filtro Anti-Manipulação OTC (ICO)",
                                    variable=self.use_otc_ico,
                                    command=self._on_ico_toggle)
        _chk_ico.pack(side="left")
        self.lockable_widgets.append(_chk_ico)

        # Badge "ICO 2.0"
        tk.Label(_ico_top, text=" ★ ICO 2.0 ",
                 bg="#7c3aed", fg="white",
                 font=("Segoe UI", 7, "bold"), padx=4, pady=1
                 ).pack(side="left", padx=(8, 0))

        _lbl(fc_ico,
             "Analisa manipulação OTC antes de cada entrada. "
             "Modo Clássico: 5 componentes fixos. "
             "Modo IA: heurística direcional — avalia CALL ou PUT separadamente.",
             italic=True)

        # Corpo configurável (threshold + pesos)
        self.f_ico_body = tk.Frame(fc_ico, bg=c["bg_card"])

        # ── Linha do threshold base ────────────────────────────────────────────
        _ico_thr_row = tk.Frame(self.f_ico_body, bg=c["bg_card"])
        _ico_thr_row.pack(fill="x", pady=(6, 2))
        tk.Label(_ico_thr_row, text="Threshold mínimo (0-1):",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9)).pack(side="left")
        self.entry_ico_threshold = ttk.Entry(_ico_thr_row, width=6)
        self.entry_ico_threshold.insert(0, self.user_config.get("ico_threshold", "0.62"))
        self.entry_ico_threshold.pack(side="left", padx=(8, 0))
        self.input_widgets.append(self.entry_ico_threshold)
        self.lockable_widgets.append(self.entry_ico_threshold)
        tk.Label(_ico_thr_row,
                 text="  (recomendado: 0.55–0.70)",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).pack(side="left", padx=(6, 0))

        # Tabela de componentes clássicos (visual, pesos fixos)
        _ico_grid = tk.Frame(self.f_ico_body, bg=c["bg_lighter"],
                              padx=8, pady=6, relief="solid", bd=1)
        _ico_grid.pack(fill="x", pady=(4, 0))

        _ico_components = [
            ("🟦 Consistência de Corpo",      "30%", "Velas com corpo forte ≥ 40% do range"),
            ("🟨 Anti-Spike Recente",         "25%", "Range das últimas 3 vs média das 7 anteriores"),
            ("🟥 Padrão de Armadilha",        "20%", "Detecta engolfos invertidos (trap clássico OTC)"),
            ("🟩 Simetria de Sombras",        "15%", "Sombras equilibradas = mercado natural"),
            ("🟪 Consistência de Momentum",   "10%", "Sem freada brusca antes da entrada"),
        ]
        for i, (name, weight, desc) in enumerate(_ico_components):
            _row_bg = c["bg_lighter"] if i % 2 == 0 else c["bg_card"]
            _r = tk.Frame(_ico_grid, bg=_row_bg)
            _r.pack(fill="x", pady=1)
            tk.Label(_r, text=name,  bg=_row_bg, fg=c["text_main"],
                     font=("Segoe UI", 8, "bold"), width=28, anchor="w").pack(side="left")
            tk.Label(_r, text=weight, bg=_row_bg, fg=c["primary"],
                     font=("Segoe UI", 8, "bold"), width=5,  anchor="center").pack(side="left")
            tk.Label(_r, text=desc,  bg=_row_bg, fg=c["text_muted"],
                     font=("Segoe UI", 7), anchor="w").pack(side="left", padx=(6, 0))

        _lbl(self.f_ico_body,
             "ICO ≥ threshold → entrada liberada  |  ICO < threshold → bloqueada\n"
             "Score aparece nos logs: 🛡️ICO(0.73)",
             italic=True)

        # ── ICO IA 2.0 — Seção expansível ─────────────────────────────────────
        _sep = tk.Frame(self.f_ico_body, bg=c.get("border", "#3a3a4a"), height=1)
        _sep.pack(fill="x", pady=(10, 6))

        _ico_ai_top = tk.Frame(self.f_ico_body, bg=c["bg_card"])
        _ico_ai_top.pack(fill="x", anchor="w")

        _chk_ico_ai = ttk.Checkbutton(_ico_ai_top,
                                       text="🧠 Ativar ICO IA Direcional (ICO 2.0)",
                                       variable=self.use_ico_ai,
                                       command=self._on_ico_ai_toggle)
        _chk_ico_ai.pack(side="left")
        self.lockable_widgets.append(_chk_ico_ai)

        tk.Label(_ico_ai_top, text=" ★ NOVO ",
                 bg=c["primary"], fg="white",
                 font=("Segoe UI", 7, "bold"), padx=4, pady=1
                 ).pack(side="left", padx=(8, 0))

        _lbl(self.f_ico_body,
             "Substitui a análise estática por heurística direcional: "
             "avalia pavio, fechamento, momentum e personalidade de mercado "
             "separadamente para CALL e PUT. Suporta APPROVE / DOWNGRADE / BLOCK.",
             italic=True)

        # Painel de configurações ICO IA
        self.f_ico_ai_panel = tk.Frame(self.f_ico_body, bg=c["bg_lighter"],
                                        padx=10, pady=8, relief="solid", bd=1)

        # Linha 1: Threshold stake alta + Risco máximo trap
        _r1 = tk.Frame(self.f_ico_ai_panel, bg=c["bg_lighter"])
        _r1.pack(fill="x", pady=2)
        tk.Label(_r1, text="Threshold stake alta (0-1):",
                 bg=c["bg_lighter"], fg=c["text_main"], font=("Segoe UI", 9)).pack(side="left")
        self.entry_ico_ai_thr_high = ttk.Entry(_r1, width=6)
        self.entry_ico_ai_thr_high.insert(0, self.user_config.get("ico_ai_thr_high_stake", "0.75"))
        self.entry_ico_ai_thr_high.pack(side="left", padx=(6, 20))
        self.input_widgets.append(self.entry_ico_ai_thr_high)
        self.lockable_widgets.append(self.entry_ico_ai_thr_high)

        tk.Label(_r1, text="Risco máximo trap (0-100):",
                 bg=c["bg_lighter"], fg=c["text_main"], font=("Segoe UI", 9)).pack(side="left")
        self.entry_ico_ai_max_trap = ttk.Entry(_r1, width=5)
        self.entry_ico_ai_max_trap.insert(0, self.user_config.get("ico_ai_max_trap_risk", "60"))
        self.entry_ico_ai_max_trap.pack(side="left", padx=(6, 0))
        self.input_widgets.append(self.entry_ico_ai_max_trap)
        self.lockable_widgets.append(self.entry_ico_ai_max_trap)

        # Linha 2: Confiança mínima ativo
        _r2 = tk.Frame(self.f_ico_ai_panel, bg=c["bg_lighter"])
        _r2.pack(fill="x", pady=2)
        tk.Label(_r2, text="Confiança mínima do ativo (0-100):",
                 bg=c["bg_lighter"], fg=c["text_main"], font=("Segoe UI", 9)).pack(side="left")
        self.entry_ico_ai_min_trust = ttk.Entry(_r2, width=5)
        self.entry_ico_ai_min_trust.insert(0, self.user_config.get("ico_ai_min_trust", "45"))
        self.entry_ico_ai_min_trust.pack(side="left", padx=(6, 0))
        self.input_widgets.append(self.entry_ico_ai_min_trust)
        self.lockable_widgets.append(self.entry_ico_ai_min_trust)

        # Linha 3: checkboxes de bloqueio
        _r3 = tk.Frame(self.f_ico_ai_panel, bg=c["bg_lighter"])
        _r3.pack(fill="x", pady=(6, 2))
        _chk_bait = ttk.Checkbutton(_r3, text="🪤 Bloquear candle isca",
                                     variable=self.ico_ai_block_bait)
        _chk_bait.pack(side="left", padx=(0, 12))
        self.lockable_widgets.append(_chk_bait)

        _chk_hostile = ttk.Checkbutton(_r3, text="📍 Bloquear pavio hostil forte",
                                        variable=self.ico_ai_block_hostile)
        _chk_hostile.pack(side="left", padx=(0, 12))
        self.lockable_widgets.append(_chk_hostile)

        _chk_wkclose = ttk.Checkbutton(_r3, text="🔚 Bloquear fechamento fraco",
                                        variable=self.ico_ai_block_weak_close)
        _chk_wkclose.pack(side="left")
        self.lockable_widgets.append(_chk_wkclose)

        # Linha 4: memória
        _r4 = tk.Frame(self.f_ico_ai_panel, bg=c["bg_lighter"])
        _r4.pack(fill="x", pady=2)
        _chk_mem = ttk.Checkbutton(_r4, text="🧬 Usar memória por ativo (trust score)",
                                    variable=self.ico_ai_use_memory)
        _chk_mem.pack(side="left")
        self.lockable_widgets.append(_chk_mem)

        # Tabela de personalidades possíveis
        _lbl(self.f_ico_ai_panel,
             "Personalidades detectadas: clean · trap · bait · exhaustion · dead · volatile\n"
             "Decisões: APPROVE (normal) · DOWNGRADE (força stake base) · BLOCK (bloqueia)\n"
             "Log: 🧠ICOAI(0.71|clean)",
             italic=True)

        # Mostra painel IA se já habilitado
        if self.use_ico_ai.get():
            self.f_ico_ai_panel.pack(fill="x", pady=(4, 0))

        # Mostra/oculta corpo conforme estado salvo
        if self.use_otc_ico.get():
            self.f_ico_body.pack(fill="x", pady=(4, 0))

        # ── Seção: Filtro de Desvio de Preço (Mercado Aberto / não-OTC) ───────
        fc_desvio = _section("━ 📉 FILTRO DE DESVIO DE PREÇO (MERCADO ABERTO) ━")

        _chk_desvio = ttk.Checkbutton(fc_desvio,
            text="📉 Bloquear entrada quando houver desvio de preço anômalo",
            variable=self.filtrar_desvio_preco,
            command=self._on_desvio_preco_toggle)
        _chk_desvio.pack(anchor="w")
        self.lockable_widgets.append(_chk_desvio)

        _lbl(fc_desvio,
             "Aplica-se apenas a ativos Abertos (não-OTC) — o OTC é sintético "
             "por natureza e não tem 'mercado real' de referência. Detecta "
             "anomalias comparando o gap atual do ativo com o comportamento "
             "estatístico DELE MESMO nos últimos candles (sem precisar de "
             "fonte externa) — o limiar se ajusta automaticamente por par: "
             "não é um percentual fixo, é um múltiplo do desvio-padrão típico "
             "daquele ativo especificamente.",
             italic=True)

        self.f_desvio_body = tk.Frame(fc_desvio, bg=c["bg_card"])

        _desvio_row1 = tk.Frame(self.f_desvio_body, bg=c["bg_card"])
        _desvio_row1.pack(fill="x", pady=(6, 2))
        tk.Label(_desvio_row1, text="Limiar de bloqueio (z-score):",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9)).pack(side="left")
        self.entry_desvio_zscore = ttk.Entry(_desvio_row1, width=6)
        self.entry_desvio_zscore.insert(0, self.user_config.get("desvio_preco_zscore_max", "3.0"))
        self.entry_desvio_zscore.pack(side="left", padx=(8, 0))
        self.input_widgets.append(self.entry_desvio_zscore)
        self.lockable_widgets.append(self.entry_desvio_zscore)
        tk.Label(_desvio_row1,
                 text="  (recomendado: 2.5–4.0 — menor = mais rígido)",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).pack(side="left", padx=(6, 0))

        _desvio_row2 = tk.Frame(self.f_desvio_body, bg=c["bg_card"])
        _desvio_row2.pack(fill="x", pady=(4, 2))
        tk.Label(_desvio_row2, text="Janela de referência (candles):",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9)).pack(side="left")
        self.entry_desvio_janela = ttk.Entry(_desvio_row2, width=6)
        self.entry_desvio_janela.insert(0, self.user_config.get("desvio_preco_janela", "50"))
        self.entry_desvio_janela.pack(side="left", padx=(8, 0))
        self.input_widgets.append(self.entry_desvio_janela)
        self.lockable_widgets.append(self.entry_desvio_janela)
        tk.Label(_desvio_row2,
                 text="  (quantos candles fechados definem o 'normal' do ativo)",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).pack(side="left", padx=(6, 0))

        _lbl(self.f_desvio_body,
             "Mede duas coisas: (1) salto entre o fechamento do candle "
             "anterior e a abertura do atual, e (2) desvio do preço em "
             "formação agora vs. o último fechamento — bloqueia se qualquer "
             "uma ultrapassar o limiar. Log: 📉🚫 Desvio de Preço.",
             italic=True)

        if self.filtrar_desvio_preco.get():
            self.f_desvio_body.pack(fill="x", pady=(4, 0))

        # ── Seção: Validação por IA externa (LLM) ─────────────────────────────
        fc_ai = _section("━ 🤖 VALIDAÇÃO POR IA EXTERNA (LLM) ━")

        _chk_ai = ttk.Checkbutton(fc_ai,
            text="🤖 Validar cada entrada com uma IA externa antes de comprar",
            variable=self.use_ai_validation,
            command=self._on_ai_validation_toggle)
        _chk_ai.pack(anchor="w")
        self.lockable_widgets.append(_chk_ai)

        _lbl(fc_ai,
             "Roda por ÚLTIMO na cadeia de filtros: só chama a IA depois que o "
             "sinal já passou por todos os filtros técnicos locais. A entrada "
             "só acontece se a IA aprovar — é um gate bloqueante, não apenas "
             "um log. Manda um resumo estatístico do sinal (nunca candles "
             "brutos) e espera uma resposta estruturada.",
             italic=True)

        self.f_ai_body = tk.Frame(fc_ai, bg=c["bg_card"])

        # ── Cadeia de fallback: Groq → Gemini → Z.ai (todos com opção grátis) ─
        _ai_chain_frame = tk.LabelFrame(
            self.f_ai_body, text=" 🔗 Provedores (fallback automático nesta ordem) ",
            bg=c["bg_card"], fg=c["text_main"], padx=8, pady=6)
        _ai_chain_frame.pack(fill="x", pady=(6, 4))

        _lbl(_ai_chain_frame,
             "Marque um ou mais. Se o provedor da vez falhar (erro de rede, "
             "chave inválida, rate-limit/cota esgotada), o robô tenta "
             "AUTOMATICAMENTE o próximo da lista, sem travar nem parar de "
             "validar entradas — nunca fica sem IA por causa de UM provedor "
             "fora do ar. Todos abaixo têm camada gratuita.",
             italic=True)

        # — Groq —
        _grq_row = tk.Frame(_ai_chain_frame, bg=c["bg_card"])
        _grq_row.pack(fill="x", pady=(6, 2))
        _chk_grq = ttk.Checkbutton(_grq_row, text="1️⃣ Groq", variable=self.ai_groq_enabled)
        _chk_grq.pack(side="left")
        self.lockable_widgets.append(_chk_grq)
        tk.Label(_grq_row, text="Modelo:", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9)).pack(side="left", padx=(14, 0))
        self.combo_ai_model = ttk.Combobox(
            _grq_row,
            values=["openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.6-27b"],
            width=20, state="readonly")
        self.combo_ai_model.set(self.user_config.get("ai_model", "openai/gpt-oss-20b"))
        self.combo_ai_model.pack(side="left", padx=(6, 0))
        self.input_widgets.append(self.combo_ai_model)
        self.lockable_widgets.append(self.combo_ai_model)

        _grq_row2 = tk.Frame(_ai_chain_frame, bg=c["bg_card"])
        _grq_row2.pack(fill="x", pady=(0, 2))
        tk.Label(_grq_row2, text="     API Key (Groq):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9)).pack(side="left")
        self.entry_ai_api_key = ttk.Entry(_grq_row2, width=38, show="•")
        self.entry_ai_api_key.insert(0, self.user_config.get("ai_api_key", ""))
        self.entry_ai_api_key.pack(side="left", padx=(8, 0))
        self.input_widgets.append(self.entry_ai_api_key)
        self.lockable_widgets.append(self.entry_ai_api_key)
        tk.Label(_grq_row2,
                 text="  (gpt-oss-20b = mais rápido, recomendado p/ M1; "
                      "gpt-oss-120b = mais analítico, melhor p/ M5+)",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).pack(side="left", padx=(6, 0))

        _grq_row3 = tk.Frame(_ai_chain_frame, bg=c["bg_card"])
        _grq_row3.pack(fill="x", pady=(0, 2))
        tk.Label(_grq_row3, text="     API Key (Groq) — 2ª chave (opcional):",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.entry_ai_api_key_2 = ttk.Entry(_grq_row3, width=38, show="•")
        self.entry_ai_api_key_2.insert(0, self.user_config.get("ai_api_key_2", ""))
        self.entry_ai_api_key_2.pack(side="left", padx=(8, 0))
        self.input_widgets.append(self.entry_ai_api_key_2)
        self.lockable_widgets.append(self.entry_ai_api_key_2)
        tk.Label(_grq_row3,
                 text="  (fallback imediato p/ 2ª conta se a 1ª cair/travar em cota)",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).pack(side="left", padx=(6, 0))

        ttk.Separator(_ai_chain_frame, orient="horizontal").pack(fill="x", pady=6)

        # — Gemini —
        _gem_row = tk.Frame(_ai_chain_frame, bg=c["bg_card"])
        _gem_row.pack(fill="x", pady=(2, 2))
        _chk_gem = ttk.Checkbutton(_gem_row, text="2️⃣ Gemini (gemini-flash-lite-latest)",
                                    variable=self.ai_gemini_enabled)
        _chk_gem.pack(side="left")
        self.lockable_widgets.append(_chk_gem)

        _gem_row2 = tk.Frame(_ai_chain_frame, bg=c["bg_card"])
        _gem_row2.pack(fill="x", pady=(0, 2))
        tk.Label(_gem_row2, text="     API Key (Gemini):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9)).pack(side="left")
        self.entry_ai_gemini_api_key = ttk.Entry(_gem_row2, width=38, show="•")
        self.entry_ai_gemini_api_key.insert(
            0, self.user_config.get("ai_gemini_api_key", ""))
        self.entry_ai_gemini_api_key.pack(side="left", padx=(8, 0))
        self.input_widgets.append(self.entry_ai_gemini_api_key)
        self.lockable_widgets.append(self.entry_ai_gemini_api_key)

        _gem_row3 = tk.Frame(_ai_chain_frame, bg=c["bg_card"])
        _gem_row3.pack(fill="x", pady=(0, 2))
        tk.Label(_gem_row3, text="     API Key (Gemini) — 2ª chave (opcional):",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.entry_ai_gemini_api_key_2 = ttk.Entry(_gem_row3, width=38, show="•")
        self.entry_ai_gemini_api_key_2.insert(0, self.user_config.get("ai_gemini_api_key_2", ""))
        self.entry_ai_gemini_api_key_2.pack(side="left", padx=(8, 0))
        self.input_widgets.append(self.entry_ai_gemini_api_key_2)
        self.lockable_widgets.append(self.entry_ai_gemini_api_key_2)

        ttk.Separator(_ai_chain_frame, orient="horizontal").pack(fill="x", pady=6)

        # — Z.ai (GLM) —
        _zai_row = tk.Frame(_ai_chain_frame, bg=c["bg_card"])
        _zai_row.pack(fill="x", pady=(2, 2))
        _chk_zai = ttk.Checkbutton(_zai_row, text="3️⃣ Z.ai (GLM)", variable=self.ai_zai_enabled)
        _chk_zai.pack(side="left")
        self.lockable_widgets.append(_chk_zai)
        tk.Label(_zai_row, text="Modelo:", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9)).pack(side="left", padx=(14, 0))
        self.combo_ai_zai_model = ttk.Combobox(
            _zai_row, values=["glm-4.5-flash", "glm-4.7-flash"],
            width=20, state="readonly")
        self.combo_ai_zai_model.set(self.user_config.get("ai_zai_model", "glm-4.5-flash"))
        self.combo_ai_zai_model.pack(side="left", padx=(6, 0))
        self.input_widgets.append(self.combo_ai_zai_model)
        self.lockable_widgets.append(self.combo_ai_zai_model)

        _zai_row2 = tk.Frame(_ai_chain_frame, bg=c["bg_card"])
        _zai_row2.pack(fill="x", pady=(0, 2))
        tk.Label(_zai_row2, text="     API Key (Z.ai):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9)).pack(side="left")
        self.entry_ai_zai_api_key = ttk.Entry(_zai_row2, width=38, show="•")
        self.entry_ai_zai_api_key.insert(0, self.user_config.get("ai_zai_api_key", ""))
        self.entry_ai_zai_api_key.pack(side="left", padx=(8, 0))
        self.input_widgets.append(self.entry_ai_zai_api_key)
        self.lockable_widgets.append(self.entry_ai_zai_api_key)
        tk.Label(_zai_row2,
                 text="  (ambos grátis; -flash = mais rápido, recomendado p/ M1)",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).pack(side="left", padx=(6, 0))

        _zai_row3 = tk.Frame(_ai_chain_frame, bg=c["bg_card"])
        _zai_row3.pack(fill="x", pady=(0, 2))
        tk.Label(_zai_row3, text="     API Key (Z.ai) — 2ª chave (opcional):",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.entry_ai_zai_api_key_2 = ttk.Entry(_zai_row3, width=38, show="•")
        self.entry_ai_zai_api_key_2.insert(0, self.user_config.get("ai_zai_api_key_2", ""))
        self.entry_ai_zai_api_key_2.pack(side="left", padx=(8, 0))
        self.input_widgets.append(self.entry_ai_zai_api_key_2)
        self.lockable_widgets.append(self.entry_ai_zai_api_key_2)

        _ai_row3 = tk.Frame(self.f_ai_body, bg=c["bg_card"])
        _ai_row3.pack(fill="x", pady=(4, 2))
        tk.Label(_ai_row3, text="Confiança mínima para aprovar (%):",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9)).pack(side="left")
        self.entry_ai_min_confidence = ttk.Entry(_ai_row3, width=6)
        self.entry_ai_min_confidence.insert(
            0, self.user_config.get("ai_min_confidence", "50"))
        self.entry_ai_min_confidence.pack(side="left", padx=(8, 0))
        self.input_widgets.append(self.entry_ai_min_confidence)
        self.lockable_widgets.append(self.entry_ai_min_confidence)

        tk.Label(_ai_row3, text="   Timeout (s):",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9)).pack(side="left")
        self.entry_ai_timeout = ttk.Entry(_ai_row3, width=6)
        self.entry_ai_timeout.insert(0, self.user_config.get("ai_timeout", "4.0"))
        self.entry_ai_timeout.pack(side="left", padx=(8, 0))
        self.input_widgets.append(self.entry_ai_timeout)
        self.lockable_widgets.append(self.entry_ai_timeout)

        _chk_ai_failopen = ttk.Checkbutton(self.f_ai_body,
            text="Se a IA falhar/atrasar, LIBERAR a entrada mesmo assim (fail-open)",
            variable=self.ai_fail_open)
        _chk_ai_failopen.pack(anchor="w", pady=(4, 2))
        self.lockable_widgets.append(_chk_ai_failopen)

        _lbl(self.f_ai_body,
             "Desmarque o fail-open se preferir BLOQUEAR a entrada sempre que "
             "a IA não responder a tempo (mais rígido, pode perder sinais "
             "válidos por falha de rede/rate-limit do provedor gratuito). "
             "Log: 🤖IA APROVADO/BLOQUEADO.",
             italic=True)

        # ── Auto IA (Sombra) — comparação de assertividade entre provedores ──
        _ai_auto_frame = tk.LabelFrame(
            self.f_ai_body, text=" 🕵️ Auto IA (Sombra) — placar de assertividade ",
            bg=c["bg_card"], fg=c["text_main"], padx=8, pady=6)
        _ai_auto_frame.pack(fill="x", pady=(8, 4))

        _chk_auto_ia = ttk.Checkbutton(
            _ai_auto_frame, text="Ativar Auto IA (Sombra)",
            variable=self.use_auto_ia)
        _chk_auto_ia.pack(anchor="w")
        self.lockable_widgets.append(_chk_auto_ia)

        _lbl(_ai_auto_frame,
             "Com 2+ provedores marcados acima (com API key preenchida), as "
             "IAs que NÃO decidiram a entrada também analisam o mesmo sinal — "
             "só para registro, nunca bloqueiam nem atrasam a ordem real. O "
             "robô compara cada opinião com o resultado do candle (real "
             "quando a entrada aconteceu, virtual/paper-trade quando não) e "
             "monta um placar de quem 'pensa melhor' nesse robô.",
             italic=True)

        ttk.Button(_ai_auto_frame, text="📊 Ver Placar das IAs",
                   command=self._open_ai_stats_window).pack(anchor="w", pady=(6, 0))

        if self.use_ai_validation.get():
            self.f_ai_body.pack(fill="x", pady=(4, 0))

        # ── Seção: Whitelist de Ativos (apenas estes ativos serão operados) ───
        fc_whitelist = _section("━ ✅ WHITELIST DE ATIVOS (Operar apenas estes) ━")

        self.var_asset_whitelist = tk.BooleanVar(
            value=bool(self.user_config.get("use_asset_whitelist", False)))
        _chk_wl = ttk.Checkbutton(fc_whitelist,
            text="✅ Operar APENAS nos ativos da lista abaixo",
            variable=self.var_asset_whitelist,
            command=lambda: self._on_whitelist_toggle())
        _chk_wl.pack(anchor="w", pady=(0, 4))
        self.lockable_widgets.append(_chk_wl)

        _f_wl_body = tk.Frame(fc_whitelist, bg=c["bg_card"])
        _f_wl_body.pack(fill="x", anchor="w")
        _f_wlL = tk.Frame(_f_wl_body, bg=c["bg_card"])
        _f_wlL.pack(side="left", anchor="nw", padx=(0, 12), fill="x", expand=True)
        _f_wlR = tk.Frame(_f_wl_body, bg=c["bg_card"])
        _f_wlR.pack(side="left", anchor="nw")

        tk.Label(_f_wlL,
                 text="Digite os ativos separados por vírgula ou quebra de linha\n"
                      "(ex: EURUSD-OTC, GBPUSD-OTC, USDJPY-OTC, EURJPY-OTC):",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8), justify="left").pack(anchor="w")

        _f_txt = tk.Frame(_f_wlL, bg=c["bg_card"])
        _f_txt.pack(fill="x", pady=(4, 4))
        _wl_sb = tk.Scrollbar(_f_txt, orient="vertical")
        _wl_sb.pack(side="right", fill="y")
        self.txt_asset_whitelist = tk.Text(
            _f_txt, height=5, width=44,
            bg=c.get("bg_input", c["bg_card"]),
            fg=c["text_main"],
            insertbackground=c["text_main"],
            relief="solid", bd=1,
            font=("Consolas", 9),
            wrap="word",
            yscrollcommand=_wl_sb.set)
        self.txt_asset_whitelist.pack(side="left", fill="x", expand=True)
        _wl_sb.config(command=self.txt_asset_whitelist.yview)
        _saved_wl = self.user_config.get("asset_whitelist_str", "")
        if _saved_wl:
            self.txt_asset_whitelist.insert("1.0", _saved_wl)
        self.input_widgets.append(self.txt_asset_whitelist)
        self.lockable_widgets.append(self.txt_asset_whitelist)

        # Status de ativos casados (atualizado em build_config / runtime)
        self.lbl_asset_whitelist_status = tk.Label(
            _f_wlL, text="ℹ️ Whitelist desativada — operando todos disponíveis",
            bg=c["bg_card"], fg=c["text_muted"],
            font=("Segoe UI", 7, "italic"),
            anchor="w", justify="left", wraplength=380)
        self.lbl_asset_whitelist_status.pack(anchor="w")

        # Botões de utilidade na coluna direita
        ttk.Button(_f_wlR, text="📥 Adicionar do\ndisponível",
                   command=lambda: self._whitelist_add_from_available()
                   ).pack(anchor="w", pady=(0, 4), fill="x")
        ttk.Button(_f_wlR, text="🗑️ Limpar lista",
                   command=lambda: self._whitelist_clear()
                   ).pack(anchor="w", pady=(0, 4), fill="x")
        ttk.Button(_f_wlR, text="🔄 Validar agora",
                   command=lambda: self._whitelist_validate()
                   ).pack(anchor="w", fill="x")

        tk.Label(fc_whitelist,
                 text="• Aceita com ou sem -OTC. A correspondência ignora maiúsculas/minúsculas.\n"
                      "• Tem prioridade sobre o Limitador: se ambos estiverem ligados, "
                      "a whitelist filtra primeiro.",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), justify="left").pack(anchor="w", pady=(4, 0))

        # ── Seção: Blacklist de Ativos (nunca operar estes) ───────────────────
        fc_blacklist = _section("━ 🚫 BLACKLIST DE ATIVOS (Nunca operar estes) ━")

        self.var_asset_blacklist = tk.BooleanVar(
            value=bool(self.user_config.get("use_asset_blacklist", False)))
        _chk_bl = ttk.Checkbutton(fc_blacklist,
            text="🚫 NUNCA operar os ativos da lista abaixo",
            variable=self.var_asset_blacklist,
            command=lambda: self._on_blacklist_toggle())
        _chk_bl.pack(anchor="w", pady=(0, 4))
        self.lockable_widgets.append(_chk_bl)

        _f_bl_body = tk.Frame(fc_blacklist, bg=c["bg_card"])
        _f_bl_body.pack(fill="x", anchor="w")
        _f_blL = tk.Frame(_f_bl_body, bg=c["bg_card"])
        _f_blL.pack(side="left", anchor="nw", padx=(0, 12), fill="x", expand=True)
        _f_blR = tk.Frame(_f_bl_body, bg=c["bg_card"])
        _f_blR.pack(side="left", anchor="nw")

        tk.Label(_f_blL,
                 text="Digite os ativos separados por vírgula ou quebra de linha\n"
                      "(ex: USDTRY-OTC, DOGE-OTC, USDZAR-OTC):",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8), justify="left").pack(anchor="w")

        _f_bltxt = tk.Frame(_f_blL, bg=c["bg_card"])
        _f_bltxt.pack(fill="x", pady=(4, 4))
        _bl_sb = tk.Scrollbar(_f_bltxt, orient="vertical")
        _bl_sb.pack(side="right", fill="y")
        self.txt_asset_blacklist = tk.Text(
            _f_bltxt, height=5, width=44,
            bg=c.get("bg_input", c["bg_card"]),
            fg=c["text_main"],
            insertbackground=c["text_main"],
            relief="solid", bd=1,
            font=("Consolas", 9),
            wrap="word",
            yscrollcommand=_bl_sb.set)
        self.txt_asset_blacklist.pack(side="left", fill="x", expand=True)
        _bl_sb.config(command=self.txt_asset_blacklist.yview)
        _saved_bl = self.user_config.get("asset_blacklist_str", "")
        if _saved_bl:
            self.txt_asset_blacklist.insert("1.0", _saved_bl)
        self.input_widgets.append(self.txt_asset_blacklist)
        self.lockable_widgets.append(self.txt_asset_blacklist)

        self.lbl_asset_blacklist_status = tk.Label(
            _f_blL, text="ℹ️ Blacklist desativada — nenhum ativo bloqueado",
            bg=c["bg_card"], fg=c["text_muted"],
            font=("Segoe UI", 7, "italic"),
            anchor="w", justify="left", wraplength=380)
        self.lbl_asset_blacklist_status.pack(anchor="w")

        ttk.Button(_f_blR, text="📥 Adicionar do\ndisponível",
                   command=lambda: self._blacklist_add_from_available()
                   ).pack(anchor="w", pady=(0, 4), fill="x")
        ttk.Button(_f_blR, text="🗑️ Limpar lista",
                   command=lambda: self._blacklist_clear()
                   ).pack(anchor="w", pady=(0, 4), fill="x")
        ttk.Button(_f_blR, text="🔄 Validar agora",
                   command=lambda: self._blacklist_validate()
                   ).pack(anchor="w", fill="x")

        tk.Label(fc_blacklist,
                 text="• Aceita com ou sem -OTC. A correspondência ignora maiúsculas/minúsculas.\n"
                      "• Tem prioridade sobre a Whitelist: se o mesmo ativo estiver nas duas "
                      "listas, ele fica de fora (a blacklist é um veto absoluto).",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), justify="left").pack(anchor="w", pady=(4, 0))

        # ── Seção: Limitador de Ativos e Banimento ────────────────────────────
        fc_assets = _section("━ 🎯 LIMITADOR DE ATIVOS ━")

        _f_al = tk.Frame(fc_assets, bg=c["bg_card"]); _f_al.pack(fill="x", anchor="w")
        _f_alL = tk.Frame(_f_al, bg=c["bg_card"]); _f_alL.pack(side="left", anchor="nw", padx=(0, 20))
        _f_alR = tk.Frame(_f_al, bg=c["bg_card"]); _f_alR.pack(side="left", anchor="nw")

        # — Limitador de quantidade
        self.var_asset_limiter = tk.BooleanVar(
            value=bool(self.user_config.get("use_asset_limiter", False)))
        _chk_al = ttk.Checkbutton(_f_alL,
            text="🎯 Limitar quantidade de ativos analisados",
            variable=self.var_asset_limiter)
        _chk_al.pack(anchor="w")
        self.lockable_widgets.append(_chk_al)

        _f_al_qty = tk.Frame(_f_alL, bg=c["bg_card"]); _f_al_qty.pack(anchor="w", pady=(2,0))
        tk.Label(_f_al_qty, text="Qtd. de ativos (ex: 10):",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.entry_asset_limit = ttk.Entry(_f_al_qty, width=5)
        self.entry_asset_limit.insert(0, self.user_config.get("asset_limit", "10"))
        self.entry_asset_limit.pack(side="left", padx=(6, 0))
        self.input_widgets.append(self.entry_asset_limit)
        self.lockable_widgets.append(self.entry_asset_limit)

        tk.Label(_f_alL,
                 text="Os N ativos com melhor histórico de acerto são selecionados\nno início de cada sessão (ranqueados por winrate do catalogador).",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), justify="left").pack(anchor="w", pady=(2, 6))

        # — Banimento automático por loss seguidos
        self.var_asset_ban = tk.BooleanVar(
            value=bool(self.user_config.get("use_asset_ban", False)))
        _chk_ban = ttk.Checkbutton(_f_alR,
            text="🚫 Banir ativo após X losses seguidos",
            variable=self.var_asset_ban)
        _chk_ban.pack(anchor="w")
        self.lockable_widgets.append(_chk_ban)

        _f_ban_row1 = tk.Frame(_f_alR, bg=c["bg_card"]); _f_ban_row1.pack(anchor="w", pady=(2,0))
        tk.Label(_f_ban_row1, text="Losses para banir:", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.entry_ban_losses = ttk.Entry(_f_ban_row1, width=4)
        self.entry_ban_losses.insert(0, self.user_config.get("ban_losses", "3"))
        self.entry_ban_losses.pack(side="left", padx=(6, 0))
        self.input_widgets.append(self.entry_ban_losses)
        self.lockable_widgets.append(self.entry_ban_losses)

        _f_ban_row2 = tk.Frame(_f_alR, bg=c["bg_card"]); _f_ban_row2.pack(anchor="w", pady=(4,0))
        tk.Label(_f_ban_row2, text="Duração do banimento:", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.combo_ban_duration = ttk.Combobox(_f_ban_row2,
            values=["5 min", "10 min", "15 min", "30 min", "1 hora", "Sessão toda"],
            width=10, state="readonly")
        _ban_dur_saved = self.user_config.get("ban_duration", "15 min")
        self.combo_ban_duration.set(_ban_dur_saved)
        self.combo_ban_duration.pack(side="left", padx=(6, 0))
        self.lockable_widgets.append(self.combo_ban_duration)

        tk.Label(_f_alR,
                 text="O ativo é ignorado pelo tempo definido.\nZera ao ganhar e reinicia a contagem.",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), justify="left").pack(anchor="w", pady=(2, 0))

        # ── Seção 2: Filtro TTZ ───────────────────────────────────────────────
        fc2 = _section("━ FILTRO HORÁRIOS TTZ ━")
        _fc2L = tk.Frame(fc2, bg=c["bg_card"]); _fc2L.pack(side="left", anchor="nw", padx=(0,16))
        _fc2R = tk.Frame(fc2, bg=c["bg_card"]); _fc2R.pack(side="left", anchor="nw")

        _chk_ttz0 = ttk.Checkbutton(_fc2L, text="🕐 Filtro Horários TTZ",
                                      variable=self.use_news_filter)
        _chk_ttz0.pack(anchor="w"); self.lockable_widgets.append(_chk_ttz0)
        self.lbl_ttz_status = tk.Label(_fc2L, text="TTZ: não atualizado",
                                        bg=c["bg_card"], fg=c["text_muted"],
                                        font=("Segoe UI", 8))
        self.lbl_ttz_status.pack(anchor="w", pady=2)
        ttk.Button(_fc2L, text="🔄 Atualizar TTZ",
                   command=self._refresh_ttz).pack(anchor="w", pady=2)
        _chk(fc2, "⏸️ Pausar em 🟠/🔴 automaticamente", self.use_ttz_autopause)

        _lbl(_fc2R, "Bloquear cores:")
        for _txt, _var in [("🔴 Vermelho", self.ttz_block_red),
                            ("🟠 Laranja",  self.ttz_block_orange),
                            ("🟡 Amarelo",  self.ttz_block_yellow),
                            ("🟢 Verde",    self.ttz_block_green)]:
            _cb = ttk.Checkbutton(_fc2R, text=_txt, variable=_var)
            _cb.pack(anchor="w"); self.lockable_widgets.append(_cb)

        # ── Seção 3: Confluências Obrigatórias ───────────────────────────────
        fc3 = _section("━ CONFLUÊNCIAS OBRIGATÓRIAS ━")
        _fc3L = tk.Frame(fc3, bg=c["bg_card"]); _fc3L.pack(side="left", anchor="nw", padx=(0,10))
        _fc3R = tk.Frame(fc3, bg=c["bg_card"]); _fc3R.pack(side="left", anchor="nw", fill="both", expand=True)

        _conf_frame = tk.Frame(_fc3L, bg=c["bg_card"])
        _conf_frame.pack(fill="x")
        self.lst_confluence = tk.Listbox(_conf_frame, selectmode="multiple", height=12,
                                          bg=c["bg_lighter"], fg="white", width=22,
                                          bd=0, highlightthickness=1,
                                          highlightbackground=c.get("border","#333"),
                                          activestyle="none",
                                          selectbackground=c["primary"],
                                          selectforeground="white",
                                          exportselection=False)
        _conf_sb = ttk.Scrollbar(_conf_frame, orient="vertical",
                                  command=self.lst_confluence.yview)
        self.lst_confluence.configure(yscrollcommand=_conf_sb.set)
        self.lst_confluence.pack(side="left", fill="both", expand=True)
        _conf_sb.pack(side="right", fill="y")
        self.input_widgets.append(self.lst_confluence)
        self.lockable_widgets.append(self.lst_confluence)

        _per_row = tk.Frame(_fc3L, bg=c["bg_card"])
        _per_row.pack(anchor="w", pady=(4, 0))
        tk.Label(_per_row, text="Período padrão:", bg=c["bg_card"],
                 fg=c["text_muted"], font=("Segoe UI", 8)).pack(side="left")
        self.entry_conf_period = ttk.Entry(_per_row, width=6)
        self.entry_conf_period.insert(0, self.user_config.get("confluence_period", "14"))
        self.entry_conf_period.pack(side="left", padx=4)
        self.input_widgets.append(self.entry_conf_period)

        confluence_options = [
            "SMA", "EMA", "MACD", "ADX", "Ichimoku Cloud", "Heikin-Ashi Trend",
            "Pearson Correlation",
            "RSI", "Estocástico", "StochRSI", "CCI (Commodity Channel Index)", "Williams %R",
            "Bollinger Bands", "ATR (Volatilidade)", "Volatilidade Adaptativa",
            "Choppiness Index", "Choppiness Range (Reversão)", "Keltner Channel", "Safe Keltner", "Donchian",
            "PSAR", "VWAP", "Zona de Valor", "Suporte e Resistência",
            "Fractais", "Divergência RSI", "Vela de Momentum",
            "Força de Volume (CPI)", "Volume Relativo (RVOL)",
            "Regime de Volatilidade (VIX-like)",
            "Pressão de Fechamento",
            "EMA Slope (Direção da Média)",
            "Consistência Direcional",
            "Z-Score de Preço (Exaustão Estatística)",
            "Aroon (Força de Tendência)",
            "Estrutura de Mercado (Topos e Fundos)",
            "Squeeze de Volatilidade (Expansão de Bandas)",
            "Pressão Direcional Acumulada",
            "Convergência de Médias (Aceleração de Momentum)",
            "Padrão de Engolfo (Confirmação de Reversão)",
            "Envelope Percentual de Média (Canal de Preço)",
            "Rompimento de Faixa Recente (Breakout de Range)",
        ]
        seen = set()
        confluence_options = [x for x in confluence_options if not (x in seen or seen.add(x))]
        for item in confluence_options:
            self.lst_confluence.insert(tk.END, item)
        saved_list = self.user_config.get("confluences_list", [])
        for i, item in enumerate(confluence_options):
            if item in saved_list:
                self.lst_confluence.selection_set(i)

        # Painel de config da confluência selecionada
        tk.Label(_fc3R, text="⚙️ Config da confluência selecionada:",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(0, 4))
        self._conf_cfg_frame = tk.Frame(_fc3R, bg=c["bg_card"],
                                         relief="solid", bd=1,
                                         highlightbackground=c.get("border","#333"),
                                         highlightthickness=1)
        self._conf_cfg_frame.pack(fill="x", pady=2)
        self._conf_cfg_lbl = tk.Label(self._conf_cfg_frame,
                                       text="(selecione uma confluência)",
                                       bg=c["bg_card"], fg=c["text_muted"],
                                       font=("Segoe UI", 8), wraplength=160, justify="left")
        self._conf_cfg_lbl.pack(anchor="w", padx=6, pady=4)

        self._conf_cfg_widgets   = {}
        self._conf_cfg_containers = {}
        _saved_cc = self.user_config.get("confluence_configs", {})

        def _make_conf_fields(name, fields):
            frm = tk.Frame(self._conf_cfg_frame, bg=c["bg_card"])
            for row_i, (lbl_txt, cfg_key, default) in enumerate(fields):
                tk.Label(frm, text=lbl_txt, bg=c["bg_card"],
                         fg=c["text_main"], font=("Segoe UI", 8)
                         ).grid(row=row_i, column=0, sticky="w", padx=4, pady=1)
                e = ttk.Entry(frm, width=7)
                e.insert(0, _saved_cc.get(cfg_key, str(default)))
                e.grid(row=row_i, column=1, sticky="w", padx=4, pady=1)
                self._conf_cfg_widgets[cfg_key] = e
                self.input_widgets.append(e)
            self._conf_cfg_containers[name] = frm
            return frm

        _CONF_FIELDS = {
            "RSI": [("Período:", "rsi_period", 14),
                    ("CALL — mín RSI:", "rsi_lo_call", 25),
                    ("CALL — máx RSI:", "rsi_hi_call", 65),
                    ("PUT  — mín RSI:", "rsi_lo_put",  35),
                    ("PUT  — máx RSI:", "rsi_hi_put",  75)],
            "SMA": [("Período:", "confluence_period", 14)],
            "EMA": [("Período:", "confluence_period", 14)],
            "Estocástico": [("Zona CALL (K ≤):", "stoch_lo", 40),
                            ("Zona PUT  (K ≥):", "stoch_hi", 60)],
            "StochRSI": [("Sobrevendido (<):", "srsi_lo", 25),
                         ("Sobrecomprado (>):", "srsi_hi", 75)],
            "Bollinger Bands": [("Período:", "bb_period", 20),
                                ("Pos CALL (≤):", "bb_pos_call", 0.45),
                                ("Pos PUT  (≥):", "bb_pos_put",  0.55)],
            "CCI (Commodity Channel Index)": [("Período:", "cci_period", 20),
                                               ("Zona CALL (CCI <):", "cci_lo", -100),
                                               ("Zona PUT  (CCI >):", "cci_hi", 100)],
            "Williams %R": [("Período:", "wr_period", 14),
                            ("Limiar (mid):", "wr_mid", -50)],
            "MACD": [("Rápida:", "macd_fast", 12),
                     ("Lenta:", "macd_slow", 26),
                     ("Sinal:", "macd_signal", 9)],
            "ADX": [("Mín ADX (tendência):", "adx_min", 20)],
            "ATR (Volatilidade)": [("Ratio mín:", "atr_ratio_min", 0.5),
                                   ("Ratio máx:", "atr_ratio_max", 2.5)],
        }
        for conf_name, fields in _CONF_FIELDS.items():
            _make_conf_fields(conf_name, fields)

        def _on_conf_select(event=None):
            sel = self.lst_confluence.curselection()
            for frm in self._conf_cfg_containers.values():
                frm.pack_forget()
            if not sel:
                self._conf_cfg_lbl.config(text="(selecione uma confluência)")
                self._conf_cfg_lbl.pack(anchor="w", padx=6, pady=4)
                return
            name = confluence_options[sel[-1]]
            if name in self._conf_cfg_containers:
                self._conf_cfg_lbl.pack_forget()
                self._conf_cfg_containers[name].pack(anchor="w", padx=4, pady=4)
            else:
                self._conf_cfg_lbl.config(text=f"{name}\n(sem parâmetros configuráveis)")
                self._conf_cfg_lbl.pack(anchor="w", padx=6, pady=4)

        self.lst_confluence.bind("<<ListboxSelect>>", _on_conf_select)


        # Consenso Multi-Estratégia removido da UI. Configs antigas seguem
        # sanitizadas para False antes de serem salvas ou enviadas à engine.

        tab_risk = ttk.Frame(self.notebook, padding=12)
        self.notebook.add(tab_risk, text=" 🛡️ Gestão ")

        risk_canvas = tk.Canvas(tab_risk, bg=c["bg_main"], highlightthickness=0, height=310)
        risk_scroll = ttk.Scrollbar(tab_risk, orient="vertical", command=risk_canvas.yview)
        risk_canvas.configure(yscrollcommand=risk_scroll.set)
        risk_scroll.pack(side="right", fill="y")
        risk_canvas.pack(side="left", fill="both", expand=True)
        f_risk = tk.Frame(risk_canvas, bg=c["bg_main"])
        risk_win = risk_canvas.create_window((0, 0), window=f_risk, anchor="nw")

        def _on_resize(e):
            risk_canvas.itemconfig(risk_win, width=e.width)
        risk_canvas.bind("<Configure>", _on_resize)
        f_risk.bind("<Configure>", lambda e: risk_canvas.configure(
            scrollregion=risk_canvas.bbox("all")))

        # ── Parâmetros Financeiros ────────────────────────────────────────────
        f_finance = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        f_finance.pack(fill="x", pady=4)
        tk.Label(f_finance, text="━ ENTRADAS E STOPS ━",
                 bg=c["bg_card"], fg=c["primary"],
                 font=("Segoe UI", 9, "bold")).grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        _flbl = dict(bg=c["bg_card"], fg=c["text_main"], font=("Segoe UI", 9))

        # ── helpers para labels dinâmicos ($ ↔ %) ────────────────────────────
        self._lbl_amount_var   = tk.StringVar(value="% da Banca:" if self.user_config.get("amount_pct")   else "Valor Entrada ($):")
        self._lbl_sw_var       = tk.StringVar(value="% Stop Win:" if self.user_config.get("stop_win_pct") else "Stop Win ($):")
        self._lbl_sl_var       = tk.StringVar(value="% Stop Loss:" if self.user_config.get("stop_loss_pct") else "Stop Loss ($):")

        def _toggle_amount_pct():
            is_pct = self.amount_pct.get()
            self._lbl_amount_var.set("% da Banca:" if is_pct else "Valor Entrada ($):")
            hint = "ex: 3  →  3% da banca" if is_pct else ""
            self._lbl_amount_hint.config(text=hint)

        def _toggle_sw_pct():
            is_pct = self.stop_win_pct.get()
            self._lbl_sw_var.set("% Stop Win:" if is_pct else "Stop Win ($):")
            hint = "ex: 5  →  5% da banca" if is_pct else ""
            self._lbl_sw_hint.config(text=hint)

        def _toggle_sl_pct():
            is_pct = self.stop_loss_pct.get()
            self._lbl_sl_var.set("% Stop Loss:" if is_pct else "Stop Loss ($):")
            hint = "ex: 40  →  40% da banca" if is_pct else ""
            self._lbl_sl_hint.config(text=hint)

        # ── Linha 1: Valor de Entrada ─────────────────────────────────────────
        tk.Label(f_finance, textvariable=self._lbl_amount_var, **_flbl).grid(row=1, column=0, sticky="w", pady=2)
        self.entry_amount = ttk.Entry(f_finance, width=10)
        self.entry_amount.insert(0, self.user_config.get("amount", "2.0"))
        self.entry_amount.grid(row=1, column=1, sticky="w", padx=8, pady=2)
        self.input_widgets.append(self.entry_amount)

        _chk_amt_pct = ttk.Checkbutton(f_finance, text="% banca",
                                        variable=self.amount_pct,
                                        command=_toggle_amount_pct)
        _chk_amt_pct.grid(row=1, column=2, sticky="w", padx=(0, 4), pady=2)
        self.lockable_widgets.append(_chk_amt_pct)

        self._lbl_amount_hint = tk.Label(f_finance,
            text=("ex: 3  →  3% da banca" if self.user_config.get("amount_pct") else ""),
            bg=c["bg_card"], fg=c["text_muted"], font=("Segoe UI", 7, "italic"))
        self._lbl_amount_hint.grid(row=1, column=3, sticky="w", padx=(0, 4))

        # ── Linha 2: Stop Win ─────────────────────────────────────────────────
        tk.Label(f_finance, textvariable=self._lbl_sw_var, **_flbl).grid(row=2, column=0, sticky="w", pady=2)
        self.entry_stop_win = ttk.Entry(f_finance, width=10)
        self.entry_stop_win.insert(0, self.user_config.get("stop_win", "50.0"))
        self.entry_stop_win.grid(row=2, column=1, sticky="w", padx=8, pady=2)
        self.input_widgets.append(self.entry_stop_win)

        _chk_sw_pct = ttk.Checkbutton(f_finance, text="% banca",
                                        variable=self.stop_win_pct,
                                        command=_toggle_sw_pct)
        _chk_sw_pct.grid(row=2, column=2, sticky="w", padx=(0, 4), pady=2)
        self.lockable_widgets.append(_chk_sw_pct)

        self._lbl_sw_hint = tk.Label(f_finance,
            text=("ex: 5  →  5% da banca" if self.user_config.get("stop_win_pct") else ""),
            bg=c["bg_card"], fg=c["text_muted"], font=("Segoe UI", 7, "italic"))
        self._lbl_sw_hint.grid(row=2, column=3, sticky="w", padx=(0, 4))

        # ── Linha 3: Stop Loss ────────────────────────────────────────────────
        tk.Label(f_finance, textvariable=self._lbl_sl_var, **_flbl).grid(row=3, column=0, sticky="w", pady=2)
        self.entry_stop_loss = ttk.Entry(f_finance, width=10)
        self.entry_stop_loss.insert(0, self.user_config.get("stop_loss", "50.0"))
        self.entry_stop_loss.grid(row=3, column=1, sticky="w", padx=8, pady=2)
        self.input_widgets.append(self.entry_stop_loss)

        _chk_sl_pct = ttk.Checkbutton(f_finance, text="% banca",
                                        variable=self.stop_loss_pct,
                                        command=_toggle_sl_pct)
        _chk_sl_pct.grid(row=3, column=2, sticky="w", padx=(0, 4), pady=2)
        self.lockable_widgets.append(_chk_sl_pct)

        self._lbl_sl_hint = tk.Label(f_finance,
            text=("ex: 40  →  40% da banca" if self.user_config.get("stop_loss_pct") else ""),
            bg=c["bg_card"], fg=c["text_muted"], font=("Segoe UI", 7, "italic"))
        self._lbl_sl_hint.grid(row=3, column=3, sticky="w", padx=(0, 4))

        tk.Label(f_finance, text="Payout Mínimo (%):", **_flbl).grid(row=4, column=0, sticky="w", pady=2)
        self.entry_min_payout = ttk.Entry(f_finance, width=10)
        self.entry_min_payout.insert(0, self.user_config.get("min_payout", "80"))
        self.entry_min_payout.grid(row=4, column=1, sticky="w", padx=8, pady=2)
        self.input_widgets.append(self.entry_min_payout)

        _chk_sop = ttk.Checkbutton(f_finance, text="🛑 Stop Loss: parar APENAS se estiver no lucro",
                        variable=self.stop_only_profit)
        _chk_sop.grid(row=5, column=0, columnspan=3, sticky="w", pady=4)
        tk.Label(f_finance, text="  (se ativado, ignora Stop Loss quando em prejuízo)",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).grid(row=6, column=0, columnspan=3, sticky="w", padx=4)
        self.lockable_widgets.append(_chk_sop)

        # ── Trava Pré-Stop Loss: liga/desliga a checagem que bloqueia a
        # entrada (e encerra a sessão) quando a próxima stake ultrapassaria
        # o Stop Loss. Desativando, essa trava some para QUALQUER
        # gerenciamento (Masaniello, Soros, Gale, etc.) ─────────────────────
        _chk_sl_lock = ttk.Checkbutton(
            f_finance,
            text="🔓 Desativar trava de Stop Loss (permite ultrapassar o Stop Loss)",
            variable=self.stop_loss_lock_enabled,
            onvalue=False, offvalue=True)
        _chk_sl_lock.grid(row=7, column=0, columnspan=3, sticky="w", pady=(0, 4))
        tk.Label(f_finance,
                 text="  (se marcado, nenhuma entrada é bloqueada pelo Stop Loss em nenhum gerenciamento)",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).grid(row=8, column=0, columnspan=3, sticky="w", padx=4)
        self.lockable_widgets.append(_chk_sl_lock)

        # ── Stop Win Adaptativo ───────────────────────────────────────────────
        f_adpsw = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8,
                           relief="solid", bd=1)
        f_adpsw.pack(fill="x", pady=(0, 4))

        # Cabeçalho
        _adp_hdr = tk.Frame(f_adpsw, bg=c["bg_card"])
        _adp_hdr.pack(fill="x")

        _chk_adp = ttk.Checkbutton(
            _adp_hdr, text="📉 Stop Win Adaptativo",
            variable=self.use_adaptive_stop_win,
            command=self._on_adaptive_sw_toggle)
        _chk_adp.pack(side="left")
        self.lockable_widgets.append(_chk_adp)

        tk.Label(_adp_hdr,
                 text="  Reduz a meta conforme a assertividade cair",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).pack(side="left", padx=6)

        # Corpo (oculto por padrão)
        self.f_adpsw_body = tk.Frame(f_adpsw, bg=c["bg_card"])

        # Cabeçalho da tabela
        _cols_lbl = [("Mín. Entradas", 12), ("Assertiv. <", 10), ("Novo Stop Win", 12)]
        for col, (txt, w) in enumerate(_cols_lbl):
            tk.Label(self.f_adpsw_body, text=txt,
                     bg=c["bg_card"], fg=c["primary"],
                     font=("Segoe UI", 8, "bold"), width=w, anchor="center"
                     ).grid(row=0, column=col, padx=4, pady=(4, 2))

        # 3 linhas de tiers configuráveis
        self._adpsw_tier_entries = []   # lista de (entry_ops, entry_wr, entry_val)
        _default_tiers = self.user_config.get("adaptive_sw_tiers", [
            {"min_ops": "6",  "wr_below": "40", "new_sw": "20"},
            {"min_ops": "6",  "wr_below": "30", "new_sw": "10"},
            {"min_ops": "6",  "wr_below": "20", "new_sw": "5"},
        ])
        for i, tier in enumerate(_default_tiers):
            e_ops = ttk.Entry(self.f_adpsw_body, width=8)
            e_ops.insert(0, tier.get("min_ops", "6"))
            e_ops.grid(row=i+1, column=0, padx=4, pady=2)

            e_wr = ttk.Entry(self.f_adpsw_body, width=8)
            e_wr.insert(0, tier.get("wr_below", ""))
            e_wr.grid(row=i+1, column=1, padx=4, pady=2)

            e_val = ttk.Entry(self.f_adpsw_body, width=8)
            e_val.insert(0, tier.get("new_sw", ""))
            e_val.grid(row=i+1, column=2, padx=4, pady=2)

            self._adpsw_tier_entries.append((e_ops, e_wr, e_val))
            self.input_widgets.extend([e_ops, e_wr, e_val])
            self.lockable_widgets.extend([e_ops, e_wr, e_val])

        tk.Label(self.f_adpsw_body,
                 text="Ex: após 6 entradas, se assertiv. < 40% → Stop Win vira R$20",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).grid(
            row=len(_default_tiers)+1, column=0, columnspan=3, sticky="w", padx=4, pady=(4, 2))

        # Mostrar/ocultar corpo conforme estado inicial
        if self.use_adaptive_stop_win.get():
            self.f_adpsw_body.pack(fill="x", pady=(4, 0))

        # Gestão selector
        f_mgmt_hdr = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        f_mgmt_hdr.pack(fill="x", pady=4)
        lbl_kw = dict(bg=c["bg_card"], fg=c["text_main"])
        tk.Label(f_mgmt_hdr, text="Gerenciamento:", bg=c["bg_card"],
                 fg=c["text_main"], font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w", pady=3)
        mgmt_list = ["Mão Fixa", "4x2", "Martingale", "Martingale Próximo Sinal", "Soros", "Soros de Recuperação", "Híbrido IA", "Masaniello", "HYDRA", "REGENESIS TOP", "ORION VAULT TURBO", "ORION HYBRID MATRIX", "BUSTERS", "TITAN", "OVERDRIVE SHADOW", "Protocolo Neural", "G.A.F.", "SALVATION"]
        if "Masaniello 2.0" not in mgmt_list:
            try:
                _mi = mgmt_list.index("Masaniello") + 1
            except ValueError:
                _mi = len(mgmt_list)
            mgmt_list.insert(_mi, "Masaniello 2.0")
        self.combo_management = ttk.Combobox(f_mgmt_hdr, values=mgmt_list, width=22, state="readonly")
        self.combo_management.set(_sanitize_management_name(self.user_config.get("management", "Martingale")))
        self.combo_management.grid(row=0, column=1, sticky="w", padx=8, pady=3)
        self.combo_management.bind("<<ComboboxSelected>>", self._on_mgmt_change)
        self.input_widgets.append(self.combo_management)

        # ── Frame Martingale (Fator + Níveis) ────────────────────────────────
        self.f_mart_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        tk.Label(self.f_mart_frame, text="Fator:", **lbl_kw).grid(row=0, column=0, sticky="w")
        self.entry_martingale_factor = ttk.Entry(self.f_mart_frame, width=8)
        self.entry_martingale_factor.insert(0, self.user_config.get("martingale_factor", "2.0"))
        self.entry_martingale_factor.grid(row=0, column=1, sticky="w", padx=8, pady=3)
        tk.Label(self.f_mart_frame, text="Níveis:", **lbl_kw).grid(row=1, column=0, sticky="w")
        self.entry_martingale_levels = ttk.Entry(self.f_mart_frame, width=8)
        self.entry_martingale_levels.insert(0, self.user_config.get("martingale_levels", "2"))
        self.entry_martingale_levels.grid(row=1, column=1, sticky="w", padx=8, pady=3)
        self.input_widgets.extend([self.entry_martingale_factor, self.entry_martingale_levels])
        self.use_adaptive_martingale = tk.BooleanVar(
            value=self.user_config.get("use_adaptive_martingale", False))
        chk_adaptive = tk.Checkbutton(
            self.f_mart_frame, text="Adaptativo (reavaliar direção no Gale)",
            variable=self.use_adaptive_martingale,
            bg=c["bg_card"], fg=c["text_main"],
            selectcolor=c["bg_lighter"], activebackground=c["bg_card"],
            font=("Segoe UI", 9))
        chk_adaptive.grid(row=2, column=0, columnspan=2, sticky="w", pady=3)

        # ── Martingale Recuperação ────────────────────────────────────────────
        tk.Frame(self.f_mart_frame, bg=c["border"], height=1).grid(
            row=3, column=0, columnspan=3, sticky="ew", pady=(6, 4))
        self.use_mart_recovery = tk.BooleanVar(
            value=self.user_config.get("use_mart_recovery", False))
        chk_mart_rec = tk.Checkbutton(
            self.f_mart_frame,
            text="🔄 Martingale Recuperação",
            variable=self.use_mart_recovery,
            command=self._on_mart_recovery_toggle,
            bg=c["bg_card"], fg=c["secondary"],
            selectcolor=c["bg_lighter"], activebackground=c["bg_card"],
            font=("Segoe UI", 9, "bold"))
        chk_mart_rec.grid(row=4, column=0, columnspan=2, sticky="w", pady=(0, 2))
        self.input_widgets.append(chk_mart_rec)
        # Sub-painel: aparece só quando ativado
        self.f_mart_rec_sub = tk.Frame(self.f_mart_frame, bg=c["bg_card"])
        self.f_mart_rec_sub.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(0, 4))
        tk.Label(self.f_mart_rec_sub,
                 text="Lucro até o Gale:",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9)).grid(row=0, column=0, sticky="w")
        self.entry_mart_rec_from = ttk.Entry(self.f_mart_rec_sub, width=5)
        self.entry_mart_rec_from.insert(0, str(self.user_config.get("mart_recovery_from_gale", "2")))
        self.entry_mart_rec_from.grid(row=0, column=1, sticky="w", padx=6, pady=2)
        self.input_widgets.append(self.entry_mart_rec_from)
        tk.Label(self.f_mart_rec_sub,
                 text="(G1..GN lucro | G(N+1)+ recupera)",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7)).grid(row=1, column=0, columnspan=3, sticky="w", padx=2)
        tk.Label(self.f_mart_rec_sub,
                 text="💡 Payout usa o campo Payout (%) acima",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7)).grid(row=2, column=0, columnspan=3, sticky="w", padx=2)
        if not self.user_config.get("use_mart_recovery", False):
            self.f_mart_rec_sub.grid_remove()

        # ── Frame Mão Fixa ────────────────────────────────────────────────────────
        self.f_mf_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        tk.Label(self.f_mf_frame, text="━ 🗂️ Mão Fixa ━",
                 bg=c["bg_card"], fg=c["primary"], font=("Segoe UI", 9, "bold")).grid(
            row=0, column=0, columnspan=4, sticky="w", pady=3)
        tk.Label(self.f_mf_frame, text="Ops Máximas:", **lbl_kw).grid(row=1, column=0, sticky="w")
        self.entry_mao_fixa_ops = ttk.Entry(self.f_mf_frame, width=8)
        self.entry_mao_fixa_ops.insert(0, self.user_config.get("mao_fixa_ops_limit", "0"))
        self.entry_mao_fixa_ops.grid(row=1, column=1, sticky="w", padx=8, pady=2)
        self.input_widgets.append(self.entry_mao_fixa_ops)
        tk.Label(self.f_mf_frame,
                 text="(0 = ilimitado)  Entrada sempre no valor base.",
                 bg=c["bg_card"], fg=c["text_muted"], font=("Segoe UI", 8)).grid(
            row=2, column=0, columnspan=4, sticky="w", pady=3)

        # ── Frame 4x2 (Mão Fixa com Stop por Contagem) ───────────────────────
        self.f_4x2_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        tk.Label(self.f_4x2_frame, text="━ 🎯 4x2 ━",
                 bg=c["bg_card"], fg=c["primary"], font=("Segoe UI", 9, "bold")).grid(
            row=0, column=0, columnspan=4, sticky="w", pady=3)
        tk.Label(self.f_4x2_frame, text="Limite de Wins:", **lbl_kw).grid(row=1, column=0, sticky="w")
        self.entry_fx2_limit_wins = ttk.Entry(self.f_4x2_frame, width=8)
        self.entry_fx2_limit_wins.insert(0, self.user_config.get("fx2_limit_wins", "4"))
        self.entry_fx2_limit_wins.grid(row=1, column=1, sticky="w", padx=8, pady=3)
        tk.Label(self.f_4x2_frame, text="Limite de Losses:", **lbl_kw).grid(row=2, column=0, sticky="w")
        self.entry_fx2_limit_losses = ttk.Entry(self.f_4x2_frame, width=8)
        self.entry_fx2_limit_losses.insert(0, self.user_config.get("fx2_limit_losses", "2"))
        self.entry_fx2_limit_losses.grid(row=2, column=1, sticky="w", padx=8, pady=3)
        tk.Label(self.f_4x2_frame,
                 text="Entrada sempre fixa. Para ao atingir\no limite de vitórias ou derrotas.",
                 bg=c["bg_card"], fg=c["text_muted"], font=("Segoe UI", 8)).grid(
            row=3, column=0, columnspan=4, sticky="w", pady=3)
        self.input_widgets.extend([self.entry_fx2_limit_wins, self.entry_fx2_limit_losses])

        # ── Frame Soros (apenas Níveis Soros) ─────────────────────────────────
        self.f_soros_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        tk.Label(self.f_soros_frame, text="Níveis Soros:", **lbl_kw).grid(row=0, column=0, sticky="w")
        self.entry_soros_levels = ttk.Entry(self.f_soros_frame, width=8)
        self.entry_soros_levels.insert(0, self.user_config.get("soros_levels", "3"))
        self.entry_soros_levels.grid(row=0, column=1, sticky="w", padx=8, pady=3)
        self.input_widgets.append(self.entry_soros_levels)

        # ── Frame Híbrido IA ────────────────────────────────────────────────
        # Gerenciamento modular por blocos + staking GRADUAL por confiança
        # da IA (3 degraus: 1.2×/1.5×/Soros completo) + freio de drawdown
        # adaptativo pelo progresso da meta diária. Sem gale: LOSS sempre
        # volta para a mão fixa do bloco.
        self.f_hybrid_ai_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        tk.Label(self.f_hybrid_ai_frame, text="━ 🧬 HÍBRIDO IA ━",
                 bg=c["bg_card"], fg=c["primary"], font=("Segoe UI", 9, "bold")).grid(
            row=0, column=0, columnspan=4, sticky="w", pady=3)

        # Toggle PRÓPRIO do Híbrido IA — trabalha JUNTO com "Validação por
        # IA" (aba Filtros), nunca separado dela. A IA que analisa a
        # ENTRADA (direção do sinal) é sempre a mesma, a da Validação por
        # IA global — esse toggle aqui NUNCA dispara uma chamada extra de
        # IA para analisar entradas. Ele só decide se a probabilidade que a
        # Validação por IA global já calculou (quando ligada) também é
        # aproveitada aqui no GERENCIAMENTO (staking gradual/soros) ou se
        # é ignorada (mão fixa mesmo com IA ligada nas entradas). Se a
        # Validação por IA global estiver desligada, não existe
        # probabilidade nenhuma pra usar — o staking gradual fica em mão
        # fixa de qualquer forma, independente deste toggle.
        self.use_hia_ai = tk.BooleanVar(value=self.user_config.get("hybrid_ai_use_ai", True))
        chk_hia_ai = tk.Checkbutton(
            self.f_hybrid_ai_frame,
            text="Aproveitar a IA da Validação por IA global também no gerenciamento (staking gradual)",
            variable=self.use_hia_ai,
            bg=c["bg_card"], fg=c["text_main"],
            selectcolor=c["bg_lighter"], activebackground=c["bg_card"],
            font=("Segoe UI", 9))
        chk_hia_ai.grid(row=1, column=0, columnspan=4, sticky="w", pady=(0, 4))
        self.input_widgets.append(chk_hia_ai)

        hia_fields = [
            ("Blocos da Meta Diária:",              "hybrid_ai_blocks",             "3",   "entry_hia_blocks"),
            ("Degrau 1 — IA mín. (%):",             "hybrid_ai_tier1_min_prob",     "60",  "entry_hia_tier1_prob"),
            ("Degrau 1 — multiplicador da stake:",  "hybrid_ai_tier1_factor",       "1.2", "entry_hia_tier1_factor"),
            ("Degrau 2 — IA mín. (%):",             "hybrid_ai_tier2_min_prob",     "75",  "entry_hia_tier2_prob"),
            ("Degrau 2 — multiplicador da stake:",  "hybrid_ai_tier2_factor",       "1.5", "entry_hia_tier2_factor"),
            ("Degrau 3 (Soros completo) — IA mín. (%):", "hybrid_ai_tier3_min_prob", "90", "entry_hia_tier3_prob"),
            ("Winrate recente p/ Soros completo (%):",   "hybrid_ai_soros_min_winrate", "60", "entry_hia_soros_wr"),
            ("Freio ativa em (% da meta):",         "hybrid_ai_tighten_at_pct",     "70",  "entry_hia_tighten_pct"),
            ("Redução da stake no freio (0-1):",    "hybrid_ai_tighten_factor",     "0.5", "entry_hia_tighten_factor"),
            ("Losses seguidos p/ travar:",          "hybrid_ai_max_consec_losses",  "4",   "entry_hia_max_losses"),
        ]
        for i, (lbl, key, default, attr) in enumerate(hia_fields):
            tk.Label(self.f_hybrid_ai_frame, text=lbl, bg=c["bg_card"],
                     fg=c["text_main"]).grid(row=i + 2, column=0, sticky="w")
            e = ttk.Entry(self.f_hybrid_ai_frame, width=10)
            e.insert(0, str(self.user_config.get(key, default)))
            e.grid(row=i + 2, column=1, sticky="w", padx=8, pady=2)
            setattr(self, attr, e)
            self.input_widgets.append(e)
        self.use_hia_pause_on_max_losses = tk.BooleanVar(
            value=self.user_config.get("hybrid_ai_pause_on_max_losses", True))
        chk_hia_pause = tk.Checkbutton(
            self.f_hybrid_ai_frame,
            text="Pausar sessão ao atingir a trava de losses seguidos",
            variable=self.use_hia_pause_on_max_losses,
            bg=c["bg_card"], fg=c["text_main"],
            selectcolor=c["bg_lighter"], activebackground=c["bg_card"],
            font=("Segoe UI", 9))
        chk_hia_pause.grid(row=len(hia_fields) + 2, column=0, columnspan=4, sticky="w", pady=(4, 2))
        self.input_widgets.append(chk_hia_pause)

        # ── Trava pós-freio (drawdown lock) ─────────────────────────────────
        # Trabalha JUNTO com o freio acima ("Freio ativa em % da meta"): uma
        # vez que o freio já foi acionado nesta sessão, se o lucro cair de
        # volta para a % configurada aqui, a sessão é encerrada na hora para
        # preservar o que já foi garantido — em vez de continuar operando
        # (mesmo em stake reduzida) num momento ruim e devolver o lucro.
        self.use_hia_lock = tk.BooleanVar(
            value=self.user_config.get("hybrid_ai_lock_enabled", False))
        chk_hia_lock = tk.Checkbutton(
            self.f_hybrid_ai_frame,
            text="Ativar trava pós-freio (encerra a sessão se o lucro cair de volta após o freio)",
            variable=self.use_hia_lock,
            bg=c["bg_card"], fg=c["text_main"],
            selectcolor=c["bg_lighter"], activebackground=c["bg_card"],
            font=("Segoe UI", 9))
        chk_hia_lock.grid(row=len(hia_fields) + 3, column=0, columnspan=4, sticky="w", pady=(4, 2))
        self.input_widgets.append(chk_hia_lock)

        tk.Label(self.f_hybrid_ai_frame, text="Encerrar se o lucro cair para (% da meta):",
                 bg=c["bg_card"], fg=c["text_main"]).grid(
            row=len(hia_fields) + 4, column=0, sticky="w")
        self.entry_hia_lock_pct = ttk.Entry(self.f_hybrid_ai_frame, width=10)
        self.entry_hia_lock_pct.insert(0, str(self.user_config.get("hybrid_ai_lock_pct", "50")))
        self.entry_hia_lock_pct.grid(row=len(hia_fields) + 4, column=1, sticky="w", padx=8, pady=2)
        self.input_widgets.append(self.entry_hia_lock_pct)

        tk.Label(self.f_hybrid_ai_frame,
                 text="Divide a Meta Diária (Stop Win) em blocos com mão fixa.\n"
                      "A cada WIN, a IA avalia a confiança do próximo sinal e a\n"
                      "stake sobe em degraus: abaixo do Degrau 1 = mão fixa;\n"
                      "Degrau 1/2 = multiplicador fixo da base; Degrau 3 = Soros\n"
                      "completo (base + lucro), que também exige o winrate\n"
                      "recente do ativo. LOSS nunca escala (sem gale) — sempre\n"
                      "volta à mão fixa do bloco. Precisa da 'Validação por IA'\n"
                      "(aba Filtros) ligada E deste toggle marcado pra sair da\n"
                      "mão fixa — sem a Validação por IA global, não existe\n"
                      "probabilidade nenhuma pra escalar o staking, então opera\n"
                      "100% mão fixa de qualquer forma.\n"
                      "Trava pós-freio: use um % MENOR que o do freio (ex.: freio\n"
                      "80% + trava 70%) — assim, se o freio já ligou e mesmo com\n"
                      "stake reduzida o lucro recuar até esse nível, a sessão é\n"
                      "encerrada ali, preservando o que já foi garantido.",
                 bg=c["bg_card"], fg=c["text_muted"], font=("Segoe UI", 8),
                 justify="left").grid(
            row=len(hia_fields) + 5, column=0, columnspan=4, sticky="w", pady=(2, 3))


        # ── Frame Masaniello ──────────────────────────────────────────────────
        self.f_masaniello_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        tk.Label(self.f_masaniello_frame, text="━ MASANIELLO ━",
                 bg=c["bg_card"], fg=c["primary"], font=("Segoe UI", 9, "bold")).grid(
            row=0, column=0, columnspan=4, sticky="w", pady=3)
        masa_fields = [
            ("Vitórias Alvo (X):", "masaniello_wins",    "6",   "entry_masa_wins"),
            ("Total Trades (Y):", "masaniello_total",    "10",  "entry_masa_total"),
            ("Capital ($):",      "masaniello_capital",  "100", "entry_masa_capital"),
            ("Payout (%):",       "masaniello_payout",   "80",  "entry_masa_payout"),
        ]
        for i, (lbl, key, default, attr) in enumerate(masa_fields):
            tk.Label(self.f_masaniello_frame, text=lbl, bg=c["bg_card"],
                     fg=c["text_main"]).grid(row=i+1, column=0, sticky="w")
            e = ttk.Entry(self.f_masaniello_frame, width=10)
            e.insert(0, self.user_config.get(key, default))
            e.grid(row=i+1, column=1, sticky="w", padx=8, pady=2)
            setattr(self, attr, e)
            self.input_widgets.append(e)
        tk.Label(self.f_masaniello_frame, text="Proteção:", bg=c["bg_card"],
                 fg=c["text_main"]).grid(row=5, column=0, sticky="w")
        self.combo_masa_protection = ttk.Combobox(
            self.f_masaniello_frame,
            values=["Conservador", "Moderado", "Agressivo"],
            width=14, state="readonly")
        self.combo_masa_protection.set(self.user_config.get("masaniello_protection", "Conservador"))
        self.combo_masa_protection.grid(row=5, column=1, sticky="w", padx=8, pady=2)
        chk_masa_guard = ttk.Checkbutton(
            self.f_masaniello_frame,
            text="Defesa TOP apos losses",
            variable=self.var_masa_guard)
        chk_masa_guard.grid(row=6, column=0, columnspan=4, sticky="w", pady=(6, 2))
        self.lockable_widgets.append(chk_masa_guard)

        tk.Label(self.f_masaniello_frame, text="Apos losses:", bg=c["bg_card"],
                 fg=c["text_main"]).grid(row=7, column=0, sticky="w")
        self.entry_masa_guard_losses = ttk.Entry(self.f_masaniello_frame, width=6)
        self.entry_masa_guard_losses.insert(
            0, self.user_config.get("masaniello_guard_loss_streak", "4"))
        self.entry_masa_guard_losses.grid(row=7, column=1, sticky="w", padx=8, pady=2)

        tk.Label(self.f_masaniello_frame, text="Top ativos:", bg=c["bg_card"],
                 fg=c["text_main"]).grid(row=7, column=2, sticky="w")
        self.entry_masa_guard_top_n = ttk.Entry(self.f_masaniello_frame, width=6)
        self.entry_masa_guard_top_n.insert(
            0, self.user_config.get("masaniello_guard_top_n", "2"))
        self.entry_masa_guard_top_n.grid(row=7, column=3, sticky="w", padx=8, pady=2)

        tk.Label(self.f_masaniello_frame, text="Min ops/ativo:", bg=c["bg_card"],
                 fg=c["text_main"]).grid(row=8, column=0, sticky="w")
        self.entry_masa_guard_min_ops = ttk.Entry(self.f_masaniello_frame, width=6)
        self.entry_masa_guard_min_ops.insert(
            0, self.user_config.get("masaniello_guard_min_ops", "2"))
        self.entry_masa_guard_min_ops.grid(row=8, column=1, sticky="w", padx=8, pady=2)
        tk.Label(self.f_masaniello_frame, text="BT velas:", bg=c["bg_card"],
                 fg=c["text_main"]).grid(row=8, column=2, sticky="w")
        self.entry_masa_guard_bt_candles = ttk.Entry(self.f_masaniello_frame, width=6)
        self.entry_masa_guard_bt_candles.insert(
            0, self.user_config.get("masaniello_guard_bt_candles", "100"))
        self.entry_masa_guard_bt_candles.grid(row=8, column=3, sticky="w", padx=8, pady=2)
        tk.Label(self.f_masaniello_frame, text="Anti-loop min:", bg=c["bg_card"],
                 fg=c["text_main"]).grid(row=9, column=0, sticky="w")
        self.entry_masa_guard_anti_loop = ttk.Entry(self.f_masaniello_frame, width=6)
        self.entry_masa_guard_anti_loop.insert(
            0, self.user_config.get("masaniello_guard_anti_loop_min", "5"))
        self.entry_masa_guard_anti_loop.grid(row=9, column=1, sticky="w", padx=8, pady=2)
        tk.Label(self.f_masaniello_frame, text="Expand top:", bg=c["bg_card"],
                 fg=c["text_main"]).grid(row=9, column=2, sticky="w")
        self.entry_masa_guard_expand_top = ttk.Entry(self.f_masaniello_frame, width=6)
        self.entry_masa_guard_expand_top.insert(
            0, self.user_config.get("masaniello_guard_expand_top_n", "5"))
        self.entry_masa_guard_expand_top.grid(row=9, column=3, sticky="w", padx=8, pady=2)
        tk.Label(self.f_masaniello_frame, text="Pausa min:", bg=c["bg_card"],
                 fg=c["text_main"]).grid(row=10, column=0, sticky="w")
        self.entry_masa_guard_pause = ttk.Entry(self.f_masaniello_frame, width=6)
        self.entry_masa_guard_pause.insert(
            0, self.user_config.get("masaniello_guard_pause_min", "10"))
        self.entry_masa_guard_pause.grid(row=10, column=1, sticky="w", padx=8, pady=2)
        self.input_widgets.extend([
            self.entry_masa_guard_losses,
            self.entry_masa_guard_top_n,
            self.entry_masa_guard_min_ops,
            self.entry_masa_guard_bt_candles,
            self.entry_masa_guard_anti_loop,
            self.entry_masa_guard_expand_top,
            self.entry_masa_guard_pause,
        ])
        self.lockable_widgets.extend([
            self.entry_masa_guard_losses,
            self.entry_masa_guard_top_n,
            self.entry_masa_guard_min_ops,
            self.entry_masa_guard_bt_candles,
            self.entry_masa_guard_anti_loop,
            self.entry_masa_guard_expand_top,
            self.entry_masa_guard_pause,
        ])
        self.lbl_masa_status = tk.Label(self.f_masaniello_frame,
                                         text="🎯 Aguardando início de ciclo",
                                         bg=c["bg_card"], fg=c["secondary"],
                                         font=("Segoe UI", 8), anchor="w")
        self.lbl_masa_status.grid(row=11, column=0, columnspan=4, sticky="w", pady=3)

        # ── Frame HYDRA ───────────────────────────────────────────────────────
        self.f_hydra_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        tk.Label(self.f_hydra_frame,
                 text="━ 🐉 HYDRA ━",
                 bg=c["bg_card"], fg=c.get("primary", "#7c4dff"),
                 font=("Segoe UI", 10, "bold")).grid(row=0, column=0, columnspan=2, pady=(0, 4))
        tk.Label(self.f_hydra_frame,
                 text="Sequência fixa de 12 degraus (baseada no valor de entrada):",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).grid(row=1, column=0, columnspan=2, sticky="w")
        tk.Label(self.f_hydra_frame,
                 text="×1 → ×1 → ×1 → ×1.5 → ×2 → ×2.5 → ×3.5 → ×5 → ×7 → ×10 → ×13.5 → ×17",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8, "bold"),
                 wraplength=280, justify="left").grid(row=2, column=0, columnspan=2, sticky="w", pady=2)
        tk.Label(self.f_hydra_frame,
                 text=(
                     "• WIN  →  entra Modo Soros (stake + lucro)\n"
                     "• Soros WIN  →  ciclo reseta ao Degrau 1\n"
                     "• Soros LOSS  →  perde só o degrau base, avança\n"
                     "• LOSS direto  →  avança para o próximo degrau\n"
                     "• 12 erros seguidos = Stop Loss atingido"
                 ),
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8), justify="left").grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.lbl_hydra_seq_preview = tk.Label(self.f_hydra_frame,
                 text="",
                 bg=c["bg_card"], fg=c.get("secondary", "#00d4e8"),
                 font=("Segoe UI", 8, "italic"), wraplength=280, justify="left")
        self.lbl_hydra_seq_preview.grid(row=4, column=0, columnspan=2, sticky="w", pady=(4, 0))

        # ── Auto-Ciclo HYDRA ──────────────────────────────────────────────────
        self.var_hydra_auto_cycle = tk.BooleanVar(
            value=bool(self.user_config.get("hydra_auto_cycle", False)))
        tk.Checkbutton(self.f_hydra_frame,
                       text="🔄 Auto-Ciclo (reinicia ao bater Stop Win)",
                       variable=self.var_hydra_auto_cycle,
                       bg=c["bg_card"], fg=c.get("primary", "#7c4dff"),
                       selectcolor=c["bg_lighter"],
                       activebackground=c["bg_card"],
                       font=("Segoe UI", 8, "bold")).grid(
            row=5, column=0, columnspan=2, sticky="w", pady=(8, 0))

        # Labels de ciclo HYDRA
        _f_hcycle = tk.Frame(self.f_hydra_frame, bg=c["bg_card"])
        _f_hcycle.grid(row=6, column=0, columnspan=2, sticky="w", pady=(2, 0))
        tk.Label(_f_hcycle, text="Ciclos:", bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.lbl_hydra_cycle_count = tk.Label(_f_hcycle, text="0",
                 bg=c["bg_card"], fg=c.get("primary", "#7c4dff"),
                 font=("Segoe UI", 8, "bold"))
        self.lbl_hydra_cycle_count.pack(side="left", padx=(4, 12))
        tk.Label(_f_hcycle, text="Total:", bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.lbl_hydra_cycle_profit = tk.Label(_f_hcycle, text="R$0.00",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8, "bold"))
        self.lbl_hydra_cycle_profit.pack(side="left", padx=(4, 0))
        self.lbl_hydra_cycle_countdown = tk.Label(self.f_hydra_frame, text="",
                 bg=c["bg_card"], fg=c.get("warning", "#ffc107"),
                 font=("Segoe UI", 8, "italic"))
        self.lbl_hydra_cycle_countdown.grid(row=7, column=0, columnspan=2, sticky="w", pady=(2, 0))

        # ── Frame HYDRA PREDADOR ──────────────────────────────────────────────
        self.f_hp_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        tk.Label(self.f_hp_frame,
                 text="━ 🦖 HYDRA PREDADOR ━",
                 bg=c["bg_card"], fg=c.get("danger", "#ff5252"),
                 font=("Segoe UI", 10, "bold")).grid(row=0, column=0, columnspan=2, pady=(0, 4))
        tk.Label(self.f_hp_frame,
                 text="Score ponderado: ⚡leading(×1.5) > lagging(×1.0)",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).grid(row=1, column=0, columnspan=2, sticky="w")

        # Linha: Entrada Batedor
        tk.Label(self.f_hp_frame, text="🐍 Batedor — valor (R$):",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9)).grid(row=2, column=0, sticky="w", pady=(6,2))
        self.entry_hp_batedor = tk.Entry(self.f_hp_frame, width=9,
                                          bg=c["bg_lighter"], fg=c["text_main"],
                                          insertbackground=c["text_main"],
                                          relief="flat", font=("Segoe UI", 9))
        self.entry_hp_batedor.insert(0, self.user_config.get("hp_batedor_amount", "2.0"))
        self.entry_hp_batedor.grid(row=2, column=1, sticky="w", padx=4)
        self.input_widgets.append(self.entry_hp_batedor)

        # Linha: Entrada Predador
        tk.Label(self.f_hp_frame, text="🦖 Predador — valor (R$):",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9)).grid(row=3, column=0, sticky="w", pady=(4,2))
        self.entry_hp_predador = tk.Entry(self.f_hp_frame, width=9,
                                           bg=c["bg_lighter"], fg=c["text_main"],
                                           insertbackground=c["text_main"],
                                           relief="flat", font=("Segoe UI", 9))
        self.entry_hp_predador.insert(0, self.user_config.get("hp_predador_amount", "10.0"))
        self.entry_hp_predador.grid(row=3, column=1, sticky="w", padx=4)
        self.input_widgets.append(self.entry_hp_predador)

        # Linha: Score mínimo Batedor
        tk.Label(self.f_hp_frame, text="Score mín. Batedor (ex: 3.0):",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).grid(row=4, column=0, sticky="w", pady=(4,2))
        self.entry_hp_s3 = tk.Entry(self.f_hp_frame, width=5,
                                     bg=c["bg_lighter"], fg=c["text_main"],
                                     insertbackground=c["text_main"],
                                     relief="flat", font=("Segoe UI", 9))
        self.entry_hp_s3.insert(0, self.user_config.get("hp_min_score_batedor", "3.0"))
        self.entry_hp_s3.grid(row=4, column=1, sticky="w", padx=4)

        # Linha: Score mínimo Predador (padrão 5.0 — Problema 2)
        tk.Label(self.f_hp_frame, text="Score mín. Predador (ex: 5.0):",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).grid(row=5, column=0, sticky="w", pady=(4,2))
        self.entry_hp_s4 = tk.Entry(self.f_hp_frame, width=5,
                                     bg=c["bg_lighter"], fg=c["text_main"],
                                     insertbackground=c["text_main"],
                                     relief="flat", font=("Segoe UI", 9))
        self.entry_hp_s4.insert(0, self.user_config.get("hp_min_score_predador", "5.0"))
        self.entry_hp_s4.grid(row=5, column=1, sticky="w", padx=4)

        # Linha: Exigir regime TREND para Predador
        self.hp_require_trend = tk.BooleanVar(
            value=self.user_config.get("hp_require_trend", True))
        ttk.Checkbutton(self.f_hp_frame,
                        text="🌊 Predador só em mercado TREND (ADX)",
                        variable=self.hp_require_trend).grid(
                            row=6, column=0, columnspan=2, sticky="w", pady=(6,0))

        # Linha: Soros máximo (cap da dívida)
        tk.Label(self.f_hp_frame, text="Soros máx (× valor Predador):",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).grid(row=8, column=0, sticky="w", pady=(4,2))
        self.entry_hp_max_soros = tk.Entry(self.f_hp_frame, width=5,
                                            bg=c["bg_lighter"], fg=c["text_main"],
                                            insertbackground=c["text_main"],
                                            relief="flat", font=("Segoe UI", 9))
        self.entry_hp_max_soros.insert(0, self.user_config.get("hp_max_soros_mult", "3.0"))
        self.entry_hp_max_soros.grid(row=8, column=1, sticky="w", padx=4)

        # Descrição compacta
        tk.Label(self.f_hp_frame,
                 text=(
                     "⚡ADX, PSAR, StochRSI, RVOL = peso 1.5 (leading)\n"
                     "·EMA, RSI, MACD, Bollinger   = peso 1.0 (lagging)\n"
                     "WIN → Soros inflado p/ quitar dívida acumulada\n"
                     "LOSS → sem escalar; dívida registrada para recuperar"
                 ),
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8), justify="left").grid(
                     row=9, column=0, columnspan=2, sticky="w", pady=(6, 0))


        # ── Frame Fênix ─────────────────────
        self.f_fenix_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        tk.Label(self.f_fenix_frame, text="─ 🦅 FÊNIX ─",
                 bg=c["bg_card"], fg=c["primary"],
                 font=("Segoe UI", 9, "bold")).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0,6))
        lbl_kw_fn = dict(bg=c["bg_card"], fg=c["text_main"])

        # Valor do Ataque
        tk.Label(self.f_fenix_frame, text="⚡ Valor do Ataque (R$):", **lbl_kw_fn).grid(row=1, column=0, sticky="w")
        self.entry_fenix_attack = tk.Entry(self.f_fenix_frame, width=10)
        self.entry_fenix_attack.insert(0, str(self.user_config.get("fenix_attack", "15.00")))
        self.entry_fenix_attack.grid(row=1, column=1, sticky="w", padx=4, pady=2)
        self.input_widgets.append(self.entry_fenix_attack)

        # Seq. Cinzas calculada automaticamente
        tk.Label(self.f_fenix_frame, text="🔥 Seq. Cinzas (auto):", **lbl_kw_fn).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(6,0))
        self.lbl_fenix_seq = tk.Label(self.f_fenix_frame, text="",
                                       bg=c["bg_card"], fg=c.get("success", "#4CAF50"),
                                       font=("Segoe UI", 8, "bold"), anchor="w")
        self.lbl_fenix_seq.grid(row=3, column=0, columnspan=2, sticky="w", padx=2, pady=2)

        # Payout para cálculo da seq.
        tk.Label(self.f_fenix_frame, text="Payout (%):", **lbl_kw_fn).grid(row=4, column=0, sticky="w", pady=(4,0))
        self.lbl_fenix_payout_ref = tk.Label(self.f_fenix_frame, text="↑ usa o Payout configurado acima",
                 bg=c["bg_card"], fg=c["text_muted"], font=("Segoe UI", 8), anchor="w")
        self.lbl_fenix_payout_ref.grid(row=4, column=1, sticky="w", padx=4)

        # Info descritiva
        tk.Label(self.f_fenix_frame,
                 text=(
                     "⚡ ATAQUE: entrada principal | WIN mantém Ataque\n"
                     "🔥 CINZAS: 6 mini-recuperações com Soros (Mão1 + Soros)\n"
                     "   Avança só se o par Mão1+Soros falhar\n"
                     "🛡️ 7 Vidas: risco líquido calculado automaticamente"
                 ),
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8), justify="left").grid(
                     row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))

        # Bind: recalcula seq ao digitar
        self.entry_fenix_attack.bind("<KeyRelease>", self._fenix_recalc_all)
        self.entry_fenix_attack.bind("<FocusOut>",   self._fenix_recalc_all)
        self.root.after(100, self._fenix_recalc_all)  # calcula inicial

        # ── REGENESIS TOP ────────────────────────────────────────────────────
        self.f_regenesis_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        _rgf = self.f_regenesis_frame
        tk.Label(_rgf, text="─ ♻ REGENESIS TOP ─",
                 bg=c["bg_card"], fg=c["primary"],
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 6))

        _rg_desc = (
            "F1 testa ativos com stake menor. Depois usa os Top N da sessão "
            "nas fases de recuperação e Soros."
        )
        tk.Label(_rgf, text=_rg_desc, bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8), wraplength=520, justify="left").pack(anchor="w", pady=(0, 6))

        def _rg_row(label, attr, key, default, hint=""):
            row = tk.Frame(_rgf, bg=c["bg_card"])
            row.pack(fill="x", pady=2)
            tk.Label(row, text=label, bg=c["bg_card"], fg=c["text_main"],
                     font=("Segoe UI", 8)).pack(side="left", padx=(0, 6))
            ent = tk.Entry(row, width=8, font=("Segoe UI", 9))
            ent.insert(0, str(self.user_config.get(key, default)))
            ent.pack(side="left")
            if hint:
                tk.Label(row, text=hint, bg=c["bg_card"], fg=c["text_muted"],
                         font=("Segoe UI", 8)).pack(side="left", padx=(6, 0))
            setattr(self, attr, ent)
            self.input_widgets.append(ent)
            return ent

        _rg_row("Recuperar dívida (%):", "entry_regenesis_recovery_pct",
                "regenesis_recovery_pct", "100", "fase 2: alvo da entrada direta")
        _rg_row("Stake teste (R$):", "entry_regenesis_test_stake",
                "regenesis_test_stake", "2.00", "F1/F4/F5 durante teste")
        _rg_row("Operações teste F1:", "entry_regenesis_test_ops",
                "regenesis_test_ops", "10", "antes de liberar recuperação")
        _rg_row("Top ativos recuperação:", "entry_regenesis_top_n",
                "regenesis_top_n", "4", "maior WR da sessão")
        _rg_row("Recup. cautela F4/F5 (%):", "entry_regenesis_caution_pct",
                "regenesis_caution_recovery_pct", "50", "alvo parcial após falhas Soros")
        _rg_row("Ops teste cautela:", "entry_regenesis_caution_ops",
                "regenesis_caution_test_ops", "10", "teste antes da recup. F4/F5")
        _rg_row("Teto stake (x base):", "entry_regenesis_max_mult",
                "regenesis_max_stake_mult", "5", "trava risco máximo da recuperação")

        self.lbl_regenesis_status = tk.Label(
            _rgf, text="♻ Aguardando início...",
            bg=c["bg_card"], fg=c["secondary"],
            font=("Segoe UI", 9, "bold"), wraplength=520, justify="left")
        self.lbl_regenesis_status.pack(anchor="w", pady=(6, 0))

        # ── ORION VAULT TURBO ───────────────────────────────────────────────
        self.f_orion_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        _orf = self.f_orion_frame
        tk.Label(_orf, text="─ 🛰️ ORION VAULT TURBO ─",
                 bg=c["bg_card"], fg=c["primary"],
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 6))

        tk.Label(
            _orf,
            text=("Sonda com stake menor, ranqueia Top Ativos da sessão e usa "
                  "recuperação normal/turbo com rajada controlada."),
            bg=c["bg_card"], fg=c["text_muted"],
            font=("Segoe UI", 8), wraplength=520, justify="left"
        ).pack(anchor="w", pady=(0, 6))

        def _orion_row(label, attr, key, default, hint=""):
            row = tk.Frame(_orf, bg=c["bg_card"])
            row.pack(fill="x", pady=2)
            tk.Label(row, text=label, bg=c["bg_card"], fg=c["text_main"],
                     font=("Segoe UI", 8)).pack(side="left", padx=(0, 6))
            ent = tk.Entry(row, width=8, font=("Segoe UI", 9))
            ent.insert(0, str(self.user_config.get(key, default)))
            ent.pack(side="left")
            if hint:
                tk.Label(row, text=hint, bg=c["bg_card"], fg=c["text_muted"],
                         font=("Segoe UI", 8)).pack(side="left", padx=(6, 0))
            setattr(self, attr, ent)
            self.input_widgets.append(ent)
            return ent

        _orion_row("Stake sonda (R$):", "entry_orion_probe_stake",
                   "orion_probe_stake", "2.00", "usa antes dos Top Ativos e no gelo")
        _orion_row("Operações sonda:", "entry_orion_probe_ops",
                   "orion_probe_ops", "12", "mínimo de amostragem da sessão")
        _orion_row("Top ativos recovery:", "entry_orion_top_n",
                   "orion_top_n", "3", "maior WR da sessão")
        _orion_row("Ops mín. por ativo:", "entry_orion_min_asset_ops",
                   "orion_min_asset_ops", "3", "para entrar no ranking Orion")
        _orion_row("WR mín. top (%):", "entry_orion_min_asset_wr",
                   "orion_min_asset_wr", "65", "0 libera melhor disponível")
        _orion_row("Recuperação normal (%):", "entry_orion_recovery_pct",
                   "orion_recovery_pct", "30", "percentual da dívida por entrada")
        _orion_row("Recuperação turbo (%):", "entry_orion_turbo_recovery_pct",
                   "orion_turbo_recovery_pct", "60", "quando dívida fica crítica")
        _orion_row("Dívida crítica (% SL):", "entry_orion_critical_debt_pct",
                   "orion_critical_debt_pct", "45", "ativa o modo turbo")
        _orion_row("Teto stake (x base):", "entry_orion_max_mult",
                   "orion_max_stake_mult", "6", "trava risco máximo")
        _orion_row("Máx. wins em rajada:", "entry_orion_max_burst",
                   "orion_max_burst_wins", "2", "pausa após sequência positiva")
        _orion_row("Gelo após falha (ops):", "entry_orion_freeze_ops",
                   "orion_freeze_ops", "2", "volta à stake sonda antes de tentar de novo")
        _orion_row("Sondas máx. c/ dívida:", "entry_orion_debt_probe_max",
                   "orion_debt_probe_max", "3", "após isso usa recovery flexível")
        _orion_row("WR flexível (%):", "entry_orion_fallback_wr",
                   "orion_fallback_wr", "50", "mínimo para fallback; 0 usa melhor disponível")

        tk.Label(_orf, text="─ 🧬 HYBRID MATRIX ─",
                 bg=c["bg_card"], fg=c["secondary"],
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(8, 2))
        tk.Label(
            _orf,
            text=("Usado no ORION HYBRID MATRIX: divide a recuperação em ciclo "
                  "Masaniello, acelera com Soros curto e usa micro-gale limitado."),
            bg=c["bg_card"], fg=c["text_muted"],
            font=("Segoe UI", 8), wraplength=520, justify="left"
        ).pack(anchor="w", pady=(0, 4))
        _orion_row("Ciclo trades:", "entry_orion_hybrid_cycle_trades",
                   "orion_hybrid_cycle_trades", "6", "tamanho do ciclo Masaniello")
        _orion_row("Wins alvo:", "entry_orion_hybrid_target_wins",
                   "orion_hybrid_target_wins", "4", "wins necessários no ciclo")
        _orion_row("Recup. hybrid normal (%):", "entry_orion_hybrid_recovery_pct",
                   "orion_hybrid_recovery_pct", "30", "alvo do bloco normal")
        _orion_row("Recup. hybrid turbo (%):", "entry_orion_hybrid_turbo_pct",
                   "orion_hybrid_turbo_pct", "50", "alvo quando dívida crítica")
        _orion_row("Soros passos:", "entry_orion_hybrid_soros_steps",
                   "orion_hybrid_soros_steps", "2", "usa lucro para acelerar")
        _orion_row("Reinvestir Soros (%):", "entry_orion_hybrid_soros_reinvest_pct",
                   "orion_hybrid_soros_reinvest_pct", "70", "parte do lucro usada no Soros")
        _orion_row("Micro-gales:", "entry_orion_hybrid_micro_gales",
                   "orion_hybrid_micro_gales", "1", "martingale curto após recovery loss")
        _orion_row("Fator micro-gale:", "entry_orion_hybrid_micro_gale_mult",
                   "orion_hybrid_micro_gale_mult", "1.45", "multiplica última stake")
        _orion_row("Buffer Stop (%):", "entry_orion_hybrid_stop_buffer",
                   "orion_hybrid_stop_buffer_pct", "92", "reduz stake antes do pré-stop")

        _hyb_boost_saved = self.user_config.get("orion_hybrid_busters_boost", True)
        if isinstance(_hyb_boost_saved, str):
            _hyb_boost_saved = _hyb_boost_saved.strip().lower() in (
                "1", "true", "yes", "on", "sim", "ativo")
        self.var_orion_hybrid_busters_boost = tk.BooleanVar(value=bool(_hyb_boost_saved))
        tk.Checkbutton(
            _orf,
            text="Boost Busters: 2W tenta quitar o bloco inteiro",
            variable=self.var_orion_hybrid_busters_boost,
            bg=c["bg_card"], fg=c["text_main"],
            selectcolor=c["bg_card"],
            activebackground=c["bg_card"], activeforeground=c["primary"],
            font=("Segoe UI", 8, "bold"),
            cursor="hand2").pack(anchor="w", pady=(3, 0))
        tk.Label(
            _orf,
            text="  usa quando Wins alvo <= 2; acelera a recuperacao sem ignorar Stop/teto",
            bg=c["bg_card"], fg=c["text_muted"],
            font=("Segoe UI", 8)).pack(anchor="w", pady=(1, 0))

        self.lbl_orion_status = tk.Label(
            _orf, text="🛰️ Aguardando início...",
            bg=c["bg_card"], fg=c["secondary"],
            font=("Segoe UI", 9, "bold"), wraplength=520, justify="left")
        self.lbl_orion_status.pack(anchor="w", pady=(6, 0))

        # ── BUSTERS ──────────────────────────────────────────────
        self.f_busters_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        tk.Label(self.f_busters_frame, text="─ 🛡️ BUSTERS ─",
                 bg=c["bg_card"], fg=c["primary"],
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 6))

        _bf = self.f_busters_frame
        _cs2 = {"bg": c["bg_card"], "fg": c["text_muted"], "font": ("Segoe UI", 8)}
        _cv2 = {"bg": c["bg_card"], "fg": c["text_main"], "font": ("Segoe UI", 9)}
        _ei2 = {"width": 8, "font": ("Segoe UI", 9)}

        # F1 Teto (limite de dívida antes de escalar para F2)
        _r0 = tk.Frame(_bf, bg=c["bg_card"])
        _r0.pack(fill="x", pady=2)
        tk.Label(_r0, text="🟢 Teto da Fase 1 (R$):", **_cs2).pack(side="left", padx=(0, 6))
        self.entry_busters_f1_limit = tk.Entry(_r0, **_ei2)
        _bst_f1_def = str(self.user_config.get("busters_f1_limit", "17.00"))
        self.entry_busters_f1_limit.insert(0, _bst_f1_def)
        self.entry_busters_f1_limit.pack(side="left")
        tk.Label(_r0, text="— Mín. 4× entrada base recomendado", **_cs2).pack(side="left", padx=(6, 0))
        self.input_widgets.append(self.entry_busters_f1_limit)

        # F3 Recuperacao (% da divida que o Soros tenta quitar)
        _r0b = tk.Frame(_bf, bg=c["bg_card"])
        _r0b.pack(fill="x", pady=2)
        tk.Label(_r0b, text="🔴 Recuperação F3 (%):", **_cs2).pack(side="left", padx=(0, 6))
        self.entry_busters_f3_recovery_pct = tk.Entry(_r0b, **_ei2)
        _bst_f3_def = str(self.user_config.get("busters_f3_recovery_pct", "50"))
        self.entry_busters_f3_recovery_pct.insert(0, _bst_f3_def)
        self.entry_busters_f3_recovery_pct.pack(side="left")
        tk.Label(_r0b, text="— 50 padrão | 100 recupera toda a dívida", **_cs2).pack(side="left", padx=(6, 0))
        self.input_widgets.append(self.entry_busters_f3_recovery_pct)

        # Trava de losses: reduz para uma stake minima temporaria antes de retomar a fase.
        _r0g = tk.Frame(_bf, bg=c["bg_card"])
        _r0g.pack(fill="x", pady=2)
        _guard_saved = self.user_config.get("busters_guard_enabled", True)
        if isinstance(_guard_saved, str):
            _guard_saved = _guard_saved.strip().lower() in ("1", "true", "yes", "on", "sim", "ativo")
        self.var_busters_guard_enabled = tk.BooleanVar(value=bool(_guard_saved))
        tk.Checkbutton(
            _r0g,
            text="Trava apos losses",
            variable=self.var_busters_guard_enabled,
            bg=c["bg_card"], fg=c["text_main"],
            selectcolor=c["bg_card"],
            activebackground=c["bg_card"], activeforeground=c["primary"],
            font=("Segoe UI", 9, "bold"),
            cursor="hand2").pack(side="left", padx=(0, 8))
        tk.Label(_r0g, text="Losses:", **_cs2).pack(side="left", padx=(0, 4))
        self.entry_busters_guard_loss_limit = tk.Entry(_r0g, **_ei2)
        self.entry_busters_guard_loss_limit.insert(
            0, str(self.user_config.get("busters_guard_loss_limit", "2")))
        self.entry_busters_guard_loss_limit.pack(side="left")
        tk.Label(_r0g, text="Stake min:", **_cs2).pack(side="left", padx=(8, 4))
        self.entry_busters_guard_min_stake = tk.Entry(_r0g, **_ei2)
        self.entry_busters_guard_min_stake.insert(
            0, str(self.user_config.get("busters_guard_min_stake", "2.00")))
        self.entry_busters_guard_min_stake.pack(side="left")
        tk.Label(_r0g, text="Wins p/ voltar:", **_cs2).pack(side="left", padx=(8, 4))
        self.entry_busters_guard_win_target = tk.Entry(_r0g, **_ei2)
        self.entry_busters_guard_win_target.insert(
            0, str(self.user_config.get("busters_guard_win_target", "2")))
        self.entry_busters_guard_win_target.pack(side="left")
        self.input_widgets.append(self.entry_busters_guard_loss_limit)
        self.input_widgets.append(self.entry_busters_guard_min_stake)
        self.input_widgets.append(self.entry_busters_guard_win_target)

        # Aumento progressivo de stake na F1
        _r0c = tk.Frame(_bf, bg=c["bg_card"])
        _r0c.pack(fill="x", pady=2)
        self.var_busters_progressive = tk.BooleanVar(
            value=bool(self.user_config.get("busters_progressive_enabled", False)))
        _chk_prog = tk.Checkbutton(
            _r0c,
            text="Aumento progressivo F1",
            variable=self.var_busters_progressive,
            bg=c["bg_card"], fg=c["text_main"],
            selectcolor=c["bg_card"],
            activebackground=c["bg_card"], activeforeground=c["primary"],
            font=("Segoe UI", 9, "bold"),
            cursor="hand2")
        _chk_prog.pack(side="left", padx=(0, 8))
        tk.Label(_r0c, text="Multiplicador:", **_cs2).pack(side="left", padx=(0, 4))
        self.entry_busters_progressive_mult = tk.Entry(_r0c, **_ei2)
        self.entry_busters_progressive_mult.insert(
            0, str(self.user_config.get("busters_progressive_mult", "2.0")))
        self.entry_busters_progressive_mult.pack(side="left")
        tk.Label(_r0c, text="Máx. entradas:", **_cs2).pack(side="left", padx=(8, 4))
        self.entry_busters_progressive_max = tk.Entry(_r0c, **_ei2)
        self.entry_busters_progressive_max.insert(
            0, str(self.user_config.get("busters_progressive_max_entries", "4")))
        self.entry_busters_progressive_max.pack(side="left")
        tk.Label(_r0c, text="— ex: 4 entradas: 4 → 8 → 16 → 32; loss reseta", **_cs2).pack(side="left", padx=(6, 0))
        self.input_widgets.append(self.entry_busters_progressive_mult)
        self.input_widgets.append(self.entry_busters_progressive_max)

        # Info das 3 fases (nova arquitetura v2)
        tk.Label(_bf,
                 text="🟢 F1 — Aceitação: entrada base sempre; acumula dívida até o teto",
                 **_cs2).pack(anchor="w", pady=(4, 0))
        tk.Label(_bf,
                 text="🟡 F2 — Recuperação 100%: base → se LOSS faz Soros 2-passos para recuperar TUDO",
                 **_cs2).pack(anchor="w")
        tk.Label(_bf,
                 text="🔴 F3 ativa se dívida ≥ 50% do Stop Loss: Soros 2 entradas recupera % configurado → F2 Soros no residual",
                 **_cs2).pack(anchor="w", pady=(0, 2))

        # Status ao vivo: fase + dívida atual
        self.lbl_busters_status = tk.Label(
            _bf,
            text="🛡️ Aguardando início...",
            bg=c["bg_card"], fg=c["secondary"],
            font=("Segoe UI", 9, "bold"))
        self.lbl_busters_status.pack(anchor="w", pady=(6, 0))

        # ── Mesmo Ativo (Entrada Instantânea) ────────────────────────────────
        _sep_ma = tk.Frame(_bf, bg=c.get("border", "#2a2d3a"), height=1)
        _sep_ma.pack(fill="x", pady=(10, 6))

        self.var_busters_same_asset = tk.BooleanVar(
            value=bool(self.user_config.get("busters_same_asset", False)))
        _chk_same = tk.Checkbutton(
            _bf,
            text="⚡ Mesmo Ativo: entrada instantânea na próxima vela",
            variable=self.var_busters_same_asset,
            bg=c["bg_card"], fg=c["text_main"],
            selectcolor=c["bg_card"],
            activebackground=c["bg_card"], activeforeground=c["primary"],
            font=("Segoe UI", 9, "bold"),
            cursor="hand2")
        _chk_same.pack(anchor="w")
        tk.Label(_bf,
                 text="  ↳ Após LOSS (BUSTERS/Soros): entra de imediato no mesmo ativo, sem aguardar sinal",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).pack(anchor="w", pady=(1, 0))
        tk.Label(_bf,
                 text="  ↳ F3 WIN intermediário: P1/P2 também vão no mesmo ativo automaticamente",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).pack(anchor="w", pady=(0, 4))

        # ── Auto-Ciclo ────────────────────────────────────────────────────────
        _sep = tk.Frame(_bf, bg=c.get("border", "#2a2d3a"), height=1)
        _sep.pack(fill="x", pady=(10, 6))

        # ── Separador ─────────────────────────────────────────────────────────
        _sep2 = tk.Frame(_bf, bg=c.get("border", "#2a2d3a"), height=1)
        _sep2.pack(fill="x", pady=(0, 6))

        self.var_busters_auto_cycle = tk.BooleanVar(
            value=bool(self.user_config.get("busters_auto_cycle", False)))
        _chk_cycle = tk.Checkbutton(
            _bf,
            text="🔄 Auto-Ciclo: reiniciar sessão ao bater Stop Win",
            variable=self.var_busters_auto_cycle,
            bg=c["bg_card"], fg=c["text_main"],
            selectcolor=c["bg_card"],
            activebackground=c["bg_card"], activeforeground=c["primary"],
            font=("Segoe UI", 9, "bold"),
            cursor="hand2")
        _chk_cycle.pack(anchor="w")
        tk.Label(_bf,
                 text="  ↳ Zera stats e reinicia automaticamente em 5s sem parar o robô",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).pack(anchor="w", pady=(1, 4))

        # Linha de status de ciclos (visível em tempo real)
        _cycle_row = tk.Frame(_bf, bg=c["bg_card"])
        _cycle_row.pack(fill="x", pady=(2, 0))
        tk.Label(_cycle_row, text="Ciclos completos:", bg=c["bg_card"],
                 fg=c["text_muted"], font=("Segoe UI", 8)).pack(side="left")
        self.lbl_busters_cycle_count = tk.Label(
            _cycle_row, text="0",
            bg=c["bg_card"], fg=c["primary"],
            font=("Segoe UI", 9, "bold"))
        self.lbl_busters_cycle_count.pack(side="left", padx=(4, 12))
        tk.Label(_cycle_row, text="Lucro acum. ciclos:", bg=c["bg_card"],
                 fg=c["text_muted"], font=("Segoe UI", 8)).pack(side="left")
        self.lbl_busters_cycle_profit = tk.Label(
            _cycle_row, text="R$0.00",
            bg=c["bg_card"], fg=c["success"],
            font=("Segoe UI", 9, "bold"))
        self.lbl_busters_cycle_profit.pack(side="left", padx=(4, 0))

        # Label de countdown (aparece durante os 5s antes de reiniciar)
        self.lbl_busters_cycle_countdown = tk.Label(
            _bf, text="",
            bg=c["bg_card"], fg=c["warning"] if "warning" in c else "#f0a500",
            font=("Segoe UI", 9, "bold"))
        self.lbl_busters_cycle_countdown.pack(anchor="w", pady=(2, 0))

        # ── BUSTERS 2.0 ───────────────────────────────────────────────────────
        self.f_busters20_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        _b20f = self.f_busters20_frame
        tk.Label(_b20f, text="─ 🛡️⚡ BUSTERS 2.0 Anti-OTC ─",
                 bg=c["bg_card"], fg=c["primary"],
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 6))

        def _b20_row(parent, label, key, default, width=6):
            row = tk.Frame(parent, bg=c["bg_card"]); row.pack(fill="x", pady=1)
            tk.Label(row, text=label, bg=c["bg_card"], fg=c["text_muted"],
                     font=("Segoe UI", 8)).pack(side="left")
            e = ttk.Entry(row, width=width)
            e.insert(0, str(self.user_config.get(key, default)))
            e.pack(side="left", padx=(6, 0))
            self.input_widgets.append(e); self.lockable_widgets.append(e)
            return e

        def _b20_chk(parent, label, key, default):
            var = tk.BooleanVar(value=bool(self.user_config.get(key, default)))
            tk.Checkbutton(parent, text=label, variable=var,
                           bg=c["bg_card"], fg=c["text_main"],
                           selectcolor=c["bg_card"],
                           activebackground=c["bg_card"],
                           font=("Segoe UI", 8, "bold"),
                           cursor="hand2").pack(anchor="w")
            return var

        def _b20_sep(parent, label=""):
            tk.Frame(parent, bg=c.get("border","#333"), height=1).pack(fill="x", pady=(6,3))
            if label:
                tk.Label(parent, text=label, bg=c["bg_card"], fg=c["primary"],
                         font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(0,3))

        # ── Geral ─────────────────────────────────────────────────────────────
        self.var_b20_guardian  = _b20_chk(_b20f, "🛡️ Guardian Anti-OTC ATIVO",      "b20_use_guardian",    True)
        self.var_b20_mem       = _b20_chk(_b20f, "🔒 Memória por ativo ATIVA",        "b20_use_asset_memory", True)
        self.var_b20_neutral   = _b20_chk(_b20f, "🚫 Bloquear candle neutral em F2",  "b20_block_neutral_f2", True)

        # ── F1 ────────────────────────────────────────────────────────────────
        _b20_sep(_b20f, "Fase 1 — Base")
        self.entry_b20_f1_limit = _b20_row(_b20f, "Teto dívida F1 (R$):", "b20_f1_limit", "10.00")

        # ── F2 ────────────────────────────────────────────────────────────────
        _b20_sep(_b20f, "Fase 2 — Recuperação")
        _f2r = tk.Frame(_b20f, bg=c["bg_card"]); _f2r.pack(fill="x", pady=1)
        tk.Label(_f2r, text="Recuperação F2 (%):", bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.combo_b20_f2_pct = ttk.Combobox(_f2r, values=["50","70","100"], width=5, state="readonly")
        self.combo_b20_f2_pct.set(str(self.user_config.get("b20_recovery_pct_f2", "70")))
        self.combo_b20_f2_pct.pack(side="left", padx=(6,14))
        self.input_widgets.append(self.combo_b20_f2_pct)
        self.entry_b20_f2_att   = _b20_row(_f2r, "Máx tentativas:", "b20_f2_max_attempts", "2", 3)

        _f2r2 = tk.Frame(_b20f, bg=c["bg_card"]); _f2r2.pack(fill="x", pady=1)
        self.entry_b20_f2_score = _b20_row(_f2r2, "Score mín F2 (%):", "b20_score_min_f2", "80", 4)
        self.entry_b20_f2_trap  = _b20_row(_f2r2, "  Trap máx F2:", "b20_trap_max_f2", "55", 4)
        self.entry_b20_f2_pause = _b20_row(_b20f, "Pausa após falha F2 (min):", "b20_f2_pause_min", "5", 4)
        self.entry_b20_trust_f2 = _b20_row(_b20f, "Confiança mín ativo F2:", "b20_trust_min_f2", "55", 4)

        # ── F3 ────────────────────────────────────────────────────────────────
        _b20_sep(_b20f, "Fase 3 — Emergência")
        self.entry_b20_f3_pct   = _b20_row(_b20f, "Gatilho F3 (% stop loss):", "b20_f3_debt_pct",       "50", 4)
        self.entry_b20_f3_rec   = _b20_row(_b20f, "Recuperação F3 (%):",       "b20_recovery_pct_f3",   "50", 4)
        _f3r = tk.Frame(_b20f, bg=c["bg_card"]); _f3r.pack(fill="x", pady=1)
        self.entry_b20_f3_score = _b20_row(_f3r, "Score mín F3 (%):", "b20_score_min_f3", "90", 4)
        self.entry_b20_f3_trap  = _b20_row(_f3r, "  Trap máx F3:", "b20_trap_max_f3", "50", 4)
        self.entry_b20_f3_fails = _b20_row(_b20f, "Máx falhas F3 antes F4:", "b20_f3_max_fails", "2", 3)
        self.entry_b20_f3_pause = _b20_row(_b20f, "Pausa após loss F3 (min):", "b20_f3_pause_min", "5", 4)
        self.entry_b20_trust_f3 = _b20_row(_b20f, "Confiança mín ativo F3:", "b20_trust_min_f3", "60", 4)

        # ── F4 ────────────────────────────────────────────────────────────────
        _b20_sep(_b20f, "Fase 4 — Hospital")
        self.entry_b20_f4_pct   = _b20_row(_b20f, "Gatilho F4 (% stop loss):", "b20_f4_debt_pct", "70", 4)
        self.entry_b20_f4_rec   = _b20_row(_b20f, "Meta recuperação F4 (%):",  "b20_f4_recovery_pct", "20", 4)
        _f4sr = tk.Frame(_b20f, bg=c["bg_card"]); _f4sr.pack(fill="x", pady=1)
        tk.Label(_f4sr, text="Stake F4:", bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.combo_b20_f4_stake = ttk.Combobox(_f4sr, values=["base","1.5x","2x"], width=6, state="readonly")
        self.combo_b20_f4_stake.set(str(self.user_config.get("b20_f4_stake", "base")))
        self.combo_b20_f4_stake.pack(side="left", padx=(6,14))
        self.input_widgets.append(self.combo_b20_f4_stake)
        _f4r = tk.Frame(_b20f, bg=c["bg_card"]); _f4r.pack(fill="x", pady=1)
        self.entry_b20_f4_score = _b20_row(_f4r, "Score mín F4 (%):", "b20_score_min_f4", "95", 4)
        self.entry_b20_f4_trap  = _b20_row(_f4r, "  Trap máx F4:", "b20_trap_max_f4", "45", 4)
        self.entry_b20_f4_pause = _b20_row(_b20f, "Pausa após loss F4 (min):", "b20_f4_pause_min", "10", 4)
        self.entry_b20_f4_max   = _b20_row(_b20f, "Máx losses F4 (p/ parar):", "b20_f4_max_losses", "2", 3)
        self.entry_b20_f4_back_f3 = _b20_row(_b20f, "Voltar F3 se dívida < (% stop):", "b20_f4_back_f3_pct", "70", 4)
        self.entry_b20_f4_back_f2 = _b20_row(_b20f, "Voltar F2 se dívida < (% stop):", "b20_f4_back_f2_pct", "40", 4)
        self.entry_b20_trust_f4   = _b20_row(_b20f, "Confiança mín ativo F4:", "b20_trust_min_f4", "65", 4)

        # ── Memória ───────────────────────────────────────────────────────────
        _b20_sep(_b20f, "Memória por ativo")
        _mr = tk.Frame(_b20f, bg=c["bg_card"]); _mr.pack(fill="x", pady=1)
        self.entry_b20_trust_init = _b20_row(_mr, "Confiança inicial:", "b20_trust_initial", "50", 4)
        self.entry_b20_blk_f2 = _b20_row(_mr, "  Bloqueio loss F2 (min):", "b20_block_after_f2", "10", 4)
        _mr2 = tk.Frame(_b20f, bg=c["bg_card"]); _mr2.pack(fill="x", pady=1)
        self.entry_b20_blk_f3 = _b20_row(_mr2, "Bloqueio loss F3 (min):", "b20_block_after_f3", "15", 4)
        self.entry_b20_blk_f4 = _b20_row(_mr2, "  Bloqueio loss F4 (min):", "b20_block_after_f4", "30", 4)

        # ── Status ao vivo ────────────────────────────────────────────────────
        self.lbl_b20_status = tk.Label(
            _b20f, text="🛡️⚡ Aguardando início...",
            bg=c["bg_card"], fg=c["secondary"],
            font=("Segoe UI", 9, "bold"))
        self.lbl_b20_status.pack(anchor="w", pady=(8, 0))
        self.f_titan_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        _tf = self.f_titan_frame
        tk.Label(_tf, text="─ ⚔️ TITAN ─",
                 bg=c["bg_card"], fg=c.get("primary", "#7c4dff"),
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 4))

        # Linha de fase atual (atualizada em tempo real)
        _titan_phase_row = tk.Frame(_tf, bg=c["bg_card"])
        _titan_phase_row.pack(fill="x", pady=(0, 6))
        tk.Label(_titan_phase_row, text="Fase:", bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.lbl_titan_phase = tk.Label(_titan_phase_row, text="🟢 NORMAL",
                 bg=c["bg_card"], fg=c.get("success", "#00e676"),
                 font=("Segoe UI", 9, "bold"))
        self.lbl_titan_phase.pack(side="left", padx=(6, 16))
        tk.Label(_titan_phase_row, text="Seq:", bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.lbl_titan_streak = tk.Label(_titan_phase_row, text="—",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9, "bold"))
        self.lbl_titan_streak.pack(side="left", padx=(4, 0))

        # Profit Lock floor label
        self.lbl_titan_lock = tk.Label(_tf, text="🔒 Profit Lock: inativo",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8, "italic"))
        self.lbl_titan_lock.pack(anchor="w", pady=(0, 6))

        # Separador
        tk.Frame(_tf, bg=c.get("border", "#333"), height=1).pack(fill="x", pady=(2, 6))

        # Parâmetros — 2 colunas
        _tL = tk.Frame(_tf, bg=c["bg_card"]); _tL.pack(side="left", anchor="nw", padx=(0, 16))
        _tR = tk.Frame(_tf, bg=c["bg_card"]); _tR.pack(side="left", anchor="nw")

        # Coluna esquerda
        tk.Label(_tL, text="Losses p/ Pulso Lento:", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_titan_lento = ttk.Entry(_tL, width=4)
        self.entry_titan_lento.insert(0, self.user_config.get("titan_lento_losses", "3"))
        self.entry_titan_lento.pack(anchor="w", pady=(2, 6))
        self.input_widgets.append(self.entry_titan_lento)

        tk.Label(_tL, text="Losses p/ Pulso Crítico:", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_titan_critico = ttk.Entry(_tL, width=4)
        self.entry_titan_critico.insert(0, self.user_config.get("titan_critico_losses", "5"))
        self.entry_titan_critico.pack(anchor="w", pady=(2, 0))
        self.input_widgets.append(self.entry_titan_critico)

        # Coluna direita
        tk.Label(_tR, text="Wins p/ Modo Turbo:", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_titan_turbo = ttk.Entry(_tR, width=4)
        self.entry_titan_turbo.insert(0, self.user_config.get("titan_turbo_wins", "2"))
        self.entry_titan_turbo.pack(anchor="w", pady=(2, 6))
        self.input_widgets.append(self.entry_titan_turbo)

        tk.Label(_tR, text="Timeout relaxar (min):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_titan_timeout = ttk.Entry(_tR, width=4)
        self.entry_titan_timeout.insert(0, self.user_config.get("titan_timeout_min", "10"))
        self.entry_titan_timeout.pack(anchor="w", pady=(2, 6))
        self.input_widgets.append(self.entry_titan_timeout)

        # Profit Lock toggle
        self.var_titan_profit_lock = tk.BooleanVar(
            value=bool(self.user_config.get("titan_profit_lock", True)))
        ttk.Checkbutton(_tR, text="🔒 Profit Lock Trailing",
                        variable=self.var_titan_profit_lock).pack(anchor="w", pady=(2, 4))

        # ── Profit Lock: tabela de gatilhos e pisos configuráveis ────────────
        tk.Frame(_tf, bg=c.get("border", "#333"), height=1).pack(fill="x", pady=(4, 6))

        tk.Label(_tf, text="🔒 Profit Lock — Gatilhos e Pisos",
                 bg=c["bg_card"], fg=c.get("primary", "#7c4dff"),
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(0, 4))

        # Cabeçalho da tabela
        _pl_hdr = tk.Frame(_tf, bg=c["bg_card"])
        _pl_hdr.pack(fill="x", pady=(0, 2))
        tk.Label(_pl_hdr, text="Quando lucro atingir",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), width=22, anchor="w").pack(side="left")
        tk.Label(_pl_hdr, text="Travar piso em",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), width=14, anchor="w").pack(side="left")

        def _pl_row(parent, label, trig_key, trig_def, piso_key, piso_def):
            row = tk.Frame(parent, bg=c["bg_card"])
            row.pack(fill="x", pady=2)
            tk.Label(row, text=label, bg=c["bg_card"], fg=c["text_main"],
                     font=("Segoe UI", 8), width=16, anchor="w").pack(side="left")
            e_trig = ttk.Entry(row, width=5)
            e_trig.insert(0, self.user_config.get(trig_key, trig_def))
            e_trig.pack(side="left", padx=(0, 2))
            tk.Label(row, text="% →", bg=c["bg_card"], fg=c["text_muted"],
                     font=("Segoe UI", 8)).pack(side="left", padx=(0, 6))
            e_piso = ttk.Entry(row, width=5)
            e_piso.insert(0, self.user_config.get(piso_key, piso_def))
            e_piso.pack(side="left", padx=(0, 2))
            tk.Label(row, text="%", bg=c["bg_card"], fg=c["text_muted"],
                     font=("Segoe UI", 8)).pack(side="left")
            self.input_widgets.append(e_trig)
            self.input_widgets.append(e_piso)
            return e_trig, e_piso

        self.entry_titan_trig1, self.entry_titan_piso1 = _pl_row(
            _tf, "🟡 Nível 1:", "titan_lock_trig1", "50", "titan_lock_piso1", "25")
        self.entry_titan_trig2, self.entry_titan_piso2 = _pl_row(
            _tf, "🟠 Nível 2:", "titan_lock_trig2", "75", "titan_lock_piso2", "50")
        self.entry_titan_trig3, self.entry_titan_piso3 = _pl_row(
            _tf, "🔴 Nível 3:", "titan_lock_trig3", "100", "titan_lock_piso3", "70")

        tk.Label(_tf,
                 text="Ex: lucro atingir 50% da meta → piso trava em 25% da meta",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).pack(anchor="w", pady=(2, 0))

        # Descrição das fases
        tk.Label(_tf,
                 text=("🟢 NORMAL: score padrão  |  🟡 LENTO: +20pts  |  🔴 CRÍTICO: +30pts + memória\n"
                       "⚡ TURBO: entra mais rápido  |  🔒 Profit Lock: piso sobe com o lucro"),
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), wraplength=300, justify="left").pack(
            anchor="w", pady=(6, 0))

        # ── G.A.F. — Gerenciamento de Assimetria Fracionada ────────────────────
        self.f_gaf_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        _gf = self.f_gaf_frame
        tk.Label(_gf, text="─ 🧮 G.A.F. — Assimetria Fracionada ─",
                 bg=c["bg_card"], fg=c.get("primary", "#7c4dff"),
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 4))

        # Linha de estado atual (atualizada em tempo real pelo status do backend)
        _gaf_state_row = tk.Frame(_gf, bg=c["bg_card"])
        _gaf_state_row.pack(fill="x", pady=(0, 6))
        tk.Label(_gaf_state_row, text="Estado:", bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.lbl_gaf_status = tk.Label(_gaf_state_row, text="🧮 MÃO 0 (Base)",
                 bg=c["bg_card"], fg=c.get("success", "#00e676"),
                 font=("Segoe UI", 9, "bold"))
        self.lbl_gaf_status.pack(side="left", padx=(6, 0))

        # Separador
        tk.Frame(_gf, bg=c.get("border", "#333"), height=1).pack(fill="x", pady=(2, 6))

        # ── Calculadora automática das mãos (perfil de risco) ──────────────
        _gaf_calc_row = tk.Frame(_gf, bg=c["bg_card"])
        _gaf_calc_row.pack(fill="x", pady=(0, 8))
        tk.Label(_gaf_calc_row, text="Nível de Alavancagem/Recuperação:",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(side="left", padx=(0, 6))
        self.combo_gaf_perfil = ttk.Combobox(
            _gaf_calc_row, values=["Conservador", "Moderado", "Extremo"],
            width=12, state="readonly")
        self.combo_gaf_perfil.set(self.user_config.get("gaf_perfil_risco", "Moderado"))
        self.combo_gaf_perfil.pack(side="left")
        self.input_widgets.append(self.combo_gaf_perfil)

        _btn_gaf_calc = tk.Button(
            _gaf_calc_row, text="🧮 Calcular Mãos", font=("Segoe UI", 8, "bold"),
            bg=c.get("primary", "#7c4dff"), fg="white", relief="flat",
            padx=8, pady=1, cursor="hand2",
            command=self._gaf_calcular_maos)
        _btn_gaf_calc.pack(side="left", padx=(8, 0))

        tk.Label(_gf,
                 text=("Escolha o perfil e clique em Calcular: as Mãos 1, 2 e 3 são preenchidas "
                       "automaticamente a partir da Mão 0 e do Payout Mínimo. Você ainda pode "
                       "ajustar qualquer valor manualmente depois."),
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), wraplength=320, justify="left").pack(
            anchor="w", pady=(0, 8))

        # Parâmetros — 2 colunas, seguindo o mesmo layout do TITAN
        _gL = tk.Frame(_gf, bg=c["bg_card"]); _gL.pack(side="left", anchor="nw", padx=(0, 16))
        _gR = tk.Frame(_gf, bg=c["bg_card"]); _gR.pack(side="left", anchor="nw")

        # Coluna esquerda — valores das 4 mãos
        tk.Label(_gL, text="Unidade Base — MÃO 0 (R$):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_gaf_mao0 = ttk.Entry(_gL, width=8)
        self.entry_gaf_mao0.insert(0, self.user_config.get("gaf_unidade_base", "4.00"))
        self.entry_gaf_mao0.pack(anchor="w", pady=(2, 6))
        self.input_widgets.append(self.entry_gaf_mao0)

        tk.Label(_gL, text="MÃO 1 — Alavancagem (R$):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_gaf_mao1 = ttk.Entry(_gL, width=8)
        self.entry_gaf_mao1.insert(0, self.user_config.get("gaf_mao1_valor", "5.72"))
        self.entry_gaf_mao1.pack(anchor="w", pady=(2, 6))
        self.input_widgets.append(self.entry_gaf_mao1)

        tk.Label(_gL, text="MÃO 2 — Recuperação (R$):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_gaf_mao2 = ttk.Entry(_gL, width=8)
        self.entry_gaf_mao2.insert(0, self.user_config.get("gaf_mao2_valor", "6.32"))
        self.entry_gaf_mao2.pack(anchor="w", pady=(2, 6))
        self.input_widgets.append(self.entry_gaf_mao2)

        tk.Label(_gL, text="MÃO 3 — Resgate Extremo (R$):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_gaf_mao3 = ttk.Entry(_gL, width=8)
        self.entry_gaf_mao3.insert(0, self.user_config.get("gaf_mao3_valor", "10.63"))
        self.entry_gaf_mao3.pack(anchor="w", pady=(2, 0))
        self.input_widgets.append(self.entry_gaf_mao3)

        # Coluna direita — regras de risco/proteção
        tk.Label(_gR, text="Payout Mínimo (%):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_gaf_payout_min = ttk.Entry(_gR, width=8)
        self.entry_gaf_payout_min.insert(0, self.user_config.get("gaf_payout_minimo", "86"))
        self.entry_gaf_payout_min.pack(anchor="w", pady=(2, 6))
        self.input_widgets.append(self.entry_gaf_payout_min)

        tk.Label(_gR, text="Stop Loss Diário (R$):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_gaf_stop_loss = ttk.Entry(_gR, width=8)
        self.entry_gaf_stop_loss.insert(0, self.user_config.get("gaf_stop_loss_diario", "100.00"))
        self.entry_gaf_stop_loss.pack(anchor="w", pady=(2, 6))
        self.input_widgets.append(self.entry_gaf_stop_loss)

        tk.Label(_gR, text="Mercy Rule — Lucro/Bloco (R$):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_gaf_mercy = ttk.Entry(_gR, width=8)
        self.entry_gaf_mercy.insert(0, self.user_config.get("gaf_mercy_rule_lucro", "10.00"))
        self.entry_gaf_mercy.pack(anchor="w", pady=(2, 6))
        self.input_widgets.append(self.entry_gaf_mercy)

        tk.Label(_gR, text="Resgate ativa abaixo de (R$):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_gaf_resgate = ttk.Entry(_gR, width=8)
        self.entry_gaf_resgate.insert(0, self.user_config.get("gaf_resgate_ativacao", "20.00"))
        self.entry_gaf_resgate.pack(anchor="w", pady=(2, 0))
        self.input_widgets.append(self.entry_gaf_resgate)

        # Terceira linha — tamanho do bloco (campo isolado, largura total)
        _gaf_bloco_row = tk.Frame(_gf, bg=c["bg_card"])
        _gaf_bloco_row.pack(fill="x", pady=(8, 0))
        tk.Label(_gaf_bloco_row, text="Sinais por Bloco:", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(side="left", padx=(0, 6))
        self.entry_gaf_bloco = ttk.Entry(_gaf_bloco_row, width=5)
        self.entry_gaf_bloco.insert(0, self.user_config.get("gaf_bloco_tamanho", "5"))
        self.entry_gaf_bloco.pack(side="left")
        self.input_widgets.append(self.entry_gaf_bloco)

        # ── Dívida Progressiva da Sessão (MÃO 2/3 escalam com o prejuízo) ──
        _gaf_divida_row = tk.Frame(_gf, bg=c["bg_card"])
        _gaf_divida_row.pack(fill="x", pady=(8, 0))
        self.use_gaf_divida_recovery = tk.BooleanVar(
            value=self.user_config.get("gaf_divida_recovery_enabled", True))
        tk.Checkbutton(
            _gaf_divida_row, text="📈 Dívida Progressiva (MÃO 2/3 escalam com a dívida da sessão)",
            variable=self.use_gaf_divida_recovery,
            bg=c["bg_card"], fg=c["text_main"], selectcolor=c.get("bg_card"),
            activebackground=c["bg_card"], font=("Segoe UI", 8)).pack(side="left")
        self.input_widgets.append(self.use_gaf_divida_recovery)

        _gaf_divida_row2 = tk.Frame(_gf, bg=c["bg_card"])
        _gaf_divida_row2.pack(fill="x", pady=(4, 0))
        tk.Label(_gaf_divida_row2, text="Recuperar por ciclo (% da dívida da sessão):",
                 bg=c["bg_card"], fg=c["text_main"], font=("Segoe UI", 8)).pack(side="left", padx=(0, 6))
        self.entry_gaf_divida_pct = ttk.Entry(_gaf_divida_row2, width=5)
        self.entry_gaf_divida_pct.insert(0, self.user_config.get("gaf_divida_recovery_pct", "30"))
        self.entry_gaf_divida_pct.pack(side="left")
        self.input_widgets.append(self.entry_gaf_divida_pct)

        tk.Label(_gf,
                 text=("A cada ciclo em que a MÃO 2 ou a MÃO 3 entrar, a entrada é aumentada "
                       "além do valor fixo pra tentar recuperar essa fração da dívida acumulada "
                       "na sessão atual. Sem teto extra — só o Stop Loss da sessão limita."),
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), wraplength=320, justify="left").pack(
            anchor="w", pady=(4, 0))


        tk.Label(_gf,
                 text=("MÃO 0→1: WIN avança | MÃO 0→2: LOSS avança | MÃO 1/2/3: qualquer resultado "
                       "encerra o ciclo e volta à MÃO 0.\n"
                       "⚠️ MÃO 3 (Resgate) arrisca o valor cheio configurado, mesmo quando ativada em "
                       "drawdown — não é um valor reduzido."),
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), wraplength=320, justify="left").pack(
            anchor="w", pady=(6, 0))

        # ── SALVATION — Gerenciamento Híbrido por Fases ────────────────────────
        self.f_salvation_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        _sf = self.f_salvation_frame
        tk.Label(_sf, text="─ 🕊️ SALVATION — Híbrido por Fases ─",
                 bg=c["bg_card"], fg=c.get("primary", "#7c4dff"),
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 4))

        # Linha de estado atual (atualizada em tempo real pelo status do backend)
        _salv_state_row = tk.Frame(_sf, bg=c["bg_card"])
        _salv_state_row.pack(fill="x", pady=(0, 6))
        tk.Label(_salv_state_row, text="Estado:", bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8)).pack(side="left")
        self.lbl_salvation_status = tk.Label(_salv_state_row, text="🕊️ FASE 1 — Base/Recuperação",
                 bg=c["bg_card"], fg=c.get("success", "#00e676"),
                 font=("Segoe UI", 9, "bold"))
        self.lbl_salvation_status.pack(side="left", padx=(6, 0))

        tk.Frame(_sf, bg=c.get("border", "#333"), height=1).pack(fill="x", pady=(2, 6))

        tk.Label(_sf,
                 text=("A entrada base usa o campo \"Valor de Entrada\" geral. O payout usado "
                       "nos cálculos de recuperação é o campo \"Payout\" geral."),
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), wraplength=320, justify="left").pack(
            anchor="w", pady=(0, 8))

        self.salvation_instant_reentry = tk.BooleanVar(
            value=self.user_config.get("salvation_instant_reentry", False))
        chk_salv_instant = tk.Checkbutton(
            _sf, text="⚡ Reentrada instantânea após LOSS (mesmo ativo, próxima vela)",
            variable=self.salvation_instant_reentry,
            bg=c["bg_card"], fg=c["text_main"],
            selectcolor=c["bg_lighter"], activebackground=c["bg_card"],
            font=("Segoe UI", 9))
        chk_salv_instant.pack(anchor="w", pady=(0, 4))
        self.input_widgets.append(self.salvation_instant_reentry)
        tk.Label(_sf,
                 text=("Desligado: após um LOSS, a próxima entrada de qualquer fase passa "
                       "pelo scan normal (pode trocar de ativo e demorar). Ligado: reentra "
                       "IMEDIATAMENTE na vela seguinte, no MESMO ativo/direção — como um "
                       "martingale de verdade. O gale de recuperação da FASE 1 já é sempre "
                       "instantâneo, independente deste toggle."),
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), wraplength=320, justify="left").pack(
            anchor="w", pady=(0, 8))

        _sL = tk.Frame(_sf, bg=c["bg_card"]); _sL.pack(side="left", anchor="nw", padx=(0, 16))
        _sR = tk.Frame(_sf, bg=c["bg_card"]); _sR.pack(side="left", anchor="nw")

        # Coluna esquerda — Fase 1 e Fase 2
        tk.Label(_sL, text="FASE 1 — Boost pós-WIN (% do lucro):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_salv_f1_boost = ttk.Entry(_sL, width=8)
        self.entry_salv_f1_boost.insert(0, self.user_config.get("salvation_f1_boost_pct", "50"))
        self.entry_salv_f1_boost.pack(anchor="w", pady=(2, 6))
        self.input_widgets.append(self.entry_salv_f1_boost)

        tk.Label(_sL, text="FASE 1 — Teto de Prejuízo (R$):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_salv_f1_ceiling = ttk.Entry(_sL, width=8)
        self.entry_salv_f1_ceiling.insert(0, self.user_config.get("salvation_f1_ceiling", "20.00"))
        self.entry_salv_f1_ceiling.pack(anchor="w", pady=(2, 6))
        self.input_widgets.append(self.entry_salv_f1_ceiling)

        tk.Label(_sL, text="FASE 2 — % da dívida na 1ª entrada:", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_salv_f2_entry1_pct = ttk.Entry(_sL, width=8)
        self.entry_salv_f2_entry1_pct.insert(0, self.user_config.get("salvation_f2_entry1_pct", "60"))
        self.entry_salv_f2_entry1_pct.pack(anchor="w", pady=(2, 6))
        self.input_widgets.append(self.entry_salv_f2_entry1_pct)

        tk.Label(_sL, text="FASE 2 — Tentativas de Soros:", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_salv_f2_attempts = ttk.Entry(_sL, width=8)
        self.entry_salv_f2_attempts.insert(0, self.user_config.get("salvation_f2_max_attempts", "3"))
        self.entry_salv_f2_attempts.pack(anchor="w", pady=(2, 0))
        self.input_widgets.append(self.entry_salv_f2_attempts)

        # Coluna direita — Fases 3, 4 e 5
        tk.Label(_sR, text="FASE 3 — % da dívida recuperada:", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_salv_f3_pct = ttk.Entry(_sR, width=8)
        self.entry_salv_f3_pct.insert(0, self.user_config.get("salvation_f3_recovery_pct", "50"))
        self.entry_salv_f3_pct.pack(anchor="w", pady=(2, 6))
        self.input_widgets.append(self.entry_salv_f3_pct)

        tk.Label(_sR, text="FASE 4 — % da dívida por entrada (2x):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_salv_f4_pct = ttk.Entry(_sR, width=8)
        self.entry_salv_f4_pct.insert(0, self.user_config.get("salvation_f4_recovery_pct", "30"))
        self.entry_salv_f4_pct.pack(anchor="w", pady=(2, 6))
        self.input_widgets.append(self.entry_salv_f4_pct)

        tk.Label(_sR, text="FASE 5 — % da dívida (3 wins seguidos):", bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 8)).pack(anchor="w")
        self.entry_salv_f5_pct = ttk.Entry(_sR, width=8)
        self.entry_salv_f5_pct.insert(0, self.user_config.get("salvation_f5_recovery_pct", "50"))
        self.entry_salv_f5_pct.pack(anchor="w", pady=(2, 0))
        self.input_widgets.append(self.entry_salv_f5_pct)

        tk.Label(_sf,
                 text=("🕊️ FASE 1: base → win vira base+boost% do lucro | loss na base → 1 gale de "
                       "recuperação | loss no boost → só a base conta, volta pra base.\n"
                       "🌊 FASE 2: combo entrada+soros tentando recuperar 100% da dívida, N tentativas.\n"
                       "🌗 FASE 3: 1 entrada recupera X% da dívida → volta à FASE 2.\n"
                       "🔥 FASE 4: 2 entradas sequenciais de Y% cada → volta à FASE 2 se ambas vencerem.\n"
                       "🆘 FASE 5: soros duplo — 3 wins seguidos recuperam Z% da dívida → volta à FASE 1."),
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), wraplength=320, justify="left").pack(
            anchor="w", pady=(10, 0))

        # ── OVERDRIVE SHADOW ──────────────────────────────────────────────────
        self.f_os_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        _of = self.f_os_frame
        tk.Label(_of, text="─ 🥷 OVERDRIVE SHADOW ─",
                 bg=c["bg_card"], fg=c.get("primary", "#7c4dff"),
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 6))

        _os_cs = {"bg": c["bg_card"], "fg": c["text_muted"], "font": ("Segoe UI", 8)}
        _os_cv = {"bg": c["bg_card"], "fg": c["text_main"], "font": ("Segoe UI", 9)}

        # Linha 1: Número de Gales
        _os_r1 = tk.Frame(_of, bg=c["bg_card"])
        _os_r1.pack(fill="x", pady=2)
        tk.Label(_os_r1, text="🔁 Nº de Gales (antes do OD):", **_os_cs).pack(side="left", padx=(0, 6))
        self.entry_os_shadow_levels = tk.Entry(_os_r1, width=5)
        self.entry_os_shadow_levels.insert(0, self.user_config.get("os_shadow_levels", "2"))
        self.entry_os_shadow_levels.pack(side="left")
        tk.Label(_os_r1, text="— Ex: 2 → Base+G1+G2+OD+SOROS", **_os_cs).pack(side="left", padx=(6, 0))
        self.input_widgets.append(self.entry_os_shadow_levels)

        # Linha 2: Multiplicadores por nível (dinâmico)
        _os_r2 = tk.Frame(_of, bg=c["bg_card"])
        _os_r2.pack(fill="x", pady=2)
        tk.Label(_os_r2, text="✖️ Multiplicadores G1, G2... (vírgula):", **_os_cs).pack(side="left", padx=(0, 6))
        self.entry_os_multipliers = tk.Entry(_os_r2, width=18)
        _saved_mults = self.user_config.get("os_gale_multipliers_str", "1.25, 1.0")
        self.entry_os_multipliers.insert(0, _saved_mults)
        self.entry_os_multipliers.pack(side="left")
        tk.Label(_os_r2, text="— Ex: 1.25, 1.0", **_os_cs).pack(side="left", padx=(6, 0))
        self.input_widgets.append(self.entry_os_multipliers)

        # Linha 3: Valor OVERDRIVE
        _os_r3 = tk.Frame(_of, bg=c["bg_card"])
        _os_r3.pack(fill="x", pady=2)
        tk.Label(_os_r3, text="⚡ Entrada OVERDRIVE (R$):", **_os_cs).pack(side="left", padx=(0, 6))
        self.entry_os_overdrive = tk.Entry(_os_r3, width=8)
        self.entry_os_overdrive.insert(0, self.user_config.get("os_overdrive_amount", "20.00"))
        self.entry_os_overdrive.pack(side="left")
        tk.Label(_os_r3, text="— G3 (Overdrive) após todos os gales", **_os_cs).pack(side="left", padx=(6, 0))
        self.input_widgets.append(self.entry_os_overdrive)

        # Linha 4: Preview do ciclo (calculado ao vivo)
        _os_r4 = tk.Frame(_of, bg=c["bg_card"])
        _os_r4.pack(fill="x", pady=(4, 2))
        self.lbl_os_preview = tk.Label(
            _os_r4, text="📋 Base → G1 → G2 → OD → SOROS",
            bg=c["bg_card"], fg=c.get("secondary", "#00d4e8"),
            font=("Segoe UI", 8))
        self.lbl_os_preview.pack(side="left")

        def _os_update_preview(*_):
            try:
                try:
                    _base = float(self.entry_amount.get())
                except Exception:
                    _base = 2.0
                _n = int(self.entry_os_shadow_levels.get() or "2")
                _mults_raw = self.entry_os_multipliers.get()
                _mults = [float(x.strip()) for x in _mults_raw.split(",") if x.strip()]
                while len(_mults) < _n:
                    _mults.append(1.0)
                _mults = _mults[:_n]
                _od = float(self.entry_os_overdrive.get() or "20")
                _use_soros = getattr(self, "use_os_soros", None) and self.use_os_soros.get()
                _payout = 0.87  # estimativa
                _parts = [f"Base R${_base:.2f}"]
                _total_lost = _base
                for i, m in enumerate(_mults):
                    v = round(_base * m, 2)
                    _parts.append(f"G{i+1} R${v:.2f}(×{m:.2f})")
                    _total_lost += v
                _od_profit = round(_od * _payout, 2)
                _parts.append(f"OD R${_od:.2f}")
                if _use_soros:
                    _soros = round(_od + _od_profit, 2)
                    _parts.append(f"SOROS R${_soros:.2f}")
                    _pior = round(_total_lost + _od, 2)
                    _net_ok = round(_od_profit + round(_soros * _payout, 2) - _total_lost, 2)
                    preview = " → ".join(_parts)
                    preview += f"\n💀 Pior caso: -R${_pior:.2f}  |  ✅ Se OD+SOROS WIN: R${_net_ok:+.2f}"
                else:
                    _pior = round(_total_lost + _od, 2)
                    _net_ok = round(_od_profit - _total_lost, 2)
                    preview = " → ".join(_parts)
                    preview += f"\n💀 Pior caso: -R${_pior:.2f}  |  ✅ Se OD WIN: R${_net_ok:+.2f} (sem Soros)"
                self.lbl_os_preview.config(text=preview)
            except Exception:
                pass

        self.entry_os_shadow_levels.bind("<KeyRelease>", _os_update_preview)
        self.entry_os_multipliers.bind("<KeyRelease>", _os_update_preview)
        self.entry_os_overdrive.bind("<KeyRelease>", _os_update_preview)
        try:
            self.entry_amount.bind("<KeyRelease>", _os_update_preview)
        except Exception:
            pass
        _os_update_preview()

        # Linha: Gale Adaptativo (exclusivo do OVERDRIVE SHADOW)
        _os_r_adp = tk.Frame(_of, bg=c["bg_card"])
        _os_r_adp.pack(fill="x", pady=(6, 2))
        self.use_os_adaptive = tk.BooleanVar(
            value=self.user_config.get("os_use_adaptive", False))
        tk.Checkbutton(
            _os_r_adp,
            text="🧠 Gale Adaptativo (reavaliar direção em cada gale do Shadow)",
            variable=self.use_os_adaptive,
            bg=c["bg_card"], fg=c["text_main"],
            selectcolor=c["bg_lighter"], activebackground=c["bg_card"],
            font=("Segoe UI", 9)
        ).pack(side="left")

        # Linha: Soros no OVERDRIVE (opcional)
        _os_r_soros = tk.Frame(_of, bg=c["bg_card"])
        _os_r_soros.pack(fill="x", pady=(2, 2))
        self.use_os_soros = tk.BooleanVar(
            value=self.user_config.get("os_use_soros", True))
        tk.Checkbutton(
            _os_r_soros,
            text="💰 Soros no OVERDRIVE (OD WIN → reinveste OD + lucro na próxima vela)",
            variable=self.use_os_soros,
            command=_os_update_preview,
            bg=c["bg_card"], fg=c["text_main"],
            selectcolor=c["bg_lighter"], activebackground=c["bg_card"],
            font=("Segoe UI", 9)
        ).pack(side="left")

        # Linha: Forçar ciclo no mesmo ativo até OD WIN
        _os_r_force = tk.Frame(_of, bg=c["bg_card"])
        _os_r_force.pack(fill="x", pady=(2, 2))
        self.use_os_force_cycle = tk.BooleanVar(
            value=self.user_config.get("os_force_cycle", False))
        tk.Checkbutton(
            _os_r_force,
            text="🔁 Forçar ciclo no mesmo ativo até OD WIN",
            variable=self.use_os_force_cycle,
            bg=c["bg_card"], fg=c["text_main"],
            selectcolor=c["bg_lighter"], activebackground=c["bg_card"],
            font=("Segoe UI", 9)
        ).pack(side="left")
        tk.Label(_of,
                 text="  Se o OVERDRIVE falhar: repete Gale→OD no mesmo ativo/direção até OD ganhar.",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).pack(anchor="w")

        # Separador + explicação das fases
        _os_sep = tk.Frame(_of, bg=c.get("border", "#333"), height=1)
        _os_sep.pack(fill="x", pady=(8, 4))
        tk.Label(_of, text="1️⃣  Base LOSS → G1 real (mesmo ativo, mesma direção, próxima vela)",
                 **_os_cs).pack(anchor="w")
        tk.Label(_of, text="2️⃣  Gales G1..Gn com multiplicadores configurados",
                 **_os_cs).pack(anchor="w")
        tk.Label(_of, text="3️⃣  Gn LOSS → ⚡ OVERDRIVE (valor fixo) na próxima vela",
                 **_os_cs).pack(anchor="w")
        tk.Label(_of, text="4️⃣  OD WIN → 💰 SOROS (OD + lucro) se ativado ✅ — ou encerra ciclo direto",
                 **_os_cs).pack(anchor="w")
        tk.Label(_of, text="5️⃣  🔁 OD LOSS + Forçar Ciclo → repete Gale→OD no mesmo ativo até OD WIN",
                 **_os_cs).pack(anchor="w")

        # Status ao vivo
        self.lbl_os_status = tk.Label(
            _of, text="🥷 Aguardando sinal...",
            bg=c["bg_card"], fg=c["secondary"],
            font=("Segoe UI", 9, "bold"))
        self.lbl_os_status.pack(anchor="w", pady=(6, 0))

        # ── PROTOCOLO NEURAL ─────────────────────────────────────────────────
        self.f_neural_frame = tk.Frame(f_risk, bg=c["bg_card"], padx=10, pady=8)
        _nf = self.f_neural_frame

        tk.Label(_nf, text="─ 🧠 PROTOCOLO NEURAL — Rolling Window ─",
                 bg=c["bg_card"], fg=c.get("primary", "#7c4dff"),
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 2))
        tk.Label(_nf,
                 text="Stake cresce com a taxa de acerto da janela e recua ao detectar exaustão.",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).pack(anchor="w", pady=(0, 8))

        # Tamanho da janela
        _nw_row = tk.Frame(_nf, bg=c["bg_card"])
        _nw_row.pack(anchor="w", pady=(0, 8))
        tk.Label(_nw_row, text="Janela (N últimas ops):",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9)).pack(side="left")
        self.entry_neural_window = ttk.Entry(_nw_row, width=5)
        self.entry_neural_window.insert(0, self.user_config.get("neural_window_size", "5"))
        self.entry_neural_window.pack(side="left", padx=(6, 10))
        self.input_widgets.append(self.entry_neural_window)
        self.lockable_widgets.append(self.entry_neural_window)
        tk.Label(_nw_row, text="(recomendado: 5)",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).pack(side="left")

        # Cabeçalho da tabela
        _nh = tk.Frame(_nf, bg=c["bg_lighter"])
        _nh.pack(fill="x", pady=(0, 1))
        for _nt, _nw in [("Wins/N", 7), ("Acerto", 7), ("Modo", 24), ("Stake R$", 9)]:
            tk.Label(_nh, text=_nt,
                     bg=c["bg_lighter"], fg=c.get("primary", "#7c4dff"),
                     font=("Segoe UI", 8, "bold"),
                     width=_nw, anchor="center").pack(side="left", padx=3, pady=3)

        # Linhas: 0..5 wins
        _neural_rows = [
            (0, "0%",   "🛡️ Sobrevivência",      "neural_stake_0", "2.00",  "#ff5252"),
            (1, "20%",  "🛡️ Defensivo",           "neural_stake_1", "2.00",  "#ff7043"),
            (2, "40%",  "⚙️ Teste / Transição",   "neural_stake_2", "4.00",  "#ffab00"),
            (3, "60%",  "🚀 Extração",             "neural_stake_3", "8.00",  "#00e676"),
            (4, "80%",  "🚀 Bote Máximo",          "neural_stake_4", "16.00", "#00b0ff"),
            (5, "100%", "🛑 Anti-Exaustão",        "neural_stake_5", "4.00",  "#e040fb"),
        ]
        self._neural_stake_entries = {}
        for _ni, (_idx, _pct, _modo, _key, _def, _cor) in enumerate(_neural_rows):
            _rbg = c["bg_card"] if _ni % 2 == 0 else c["bg_lighter"]
            _nr = tk.Frame(_nf, bg=_rbg)
            _nr.pack(fill="x", pady=0)
            tk.Label(_nr, text=f"{_idx}/5",
                     bg=_rbg, fg=_cor,
                     font=("Consolas", 9, "bold"),
                     width=7, anchor="center").pack(side="left", padx=3, pady=3)
            tk.Label(_nr, text=_pct,
                     bg=_rbg, fg=c["text_muted"],
                     font=("Segoe UI", 8), width=7, anchor="center").pack(side="left")
            tk.Label(_nr, text=_modo,
                     bg=_rbg, fg=c["text_main"],
                     font=("Segoe UI", 8), width=24, anchor="w").pack(side="left")
            _e = ttk.Entry(_nr, width=8)
            _e.insert(0, str(self.user_config.get(_key, _def)))
            _e.pack(side="left", padx=(4, 6), pady=2)
            self._neural_stake_entries[_idx] = _e
            self.input_widgets.append(_e)
            self.lockable_widgets.append(_e)

        tk.Label(_nf,
                 text="⚠️ Nível 5 (100%): robô REDUZ a stake — correção após 5 wins seguidos é iminente. "
                      "Esta é a inovação Anti-Soros.",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), wraplength=420, justify="left"
                 ).pack(anchor="w", pady=(6, 0))

        # ── Separador das melhorias ───────────────────────────────────────────
        tk.Frame(_nf, bg=c.get("border", "#2a2d3a"), height=1).pack(fill="x", pady=(12, 8))
        tk.Label(_nf, text="⚡ Proteções Inteligentes",
                 bg=c["bg_card"], fg=c.get("primary", "#7c4dff"),
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 6))

        # ── Melhoria #1: Freio de Emergência ─────────────────────────────────
        _frm1 = tk.Frame(_nf, bg=c["bg_card"]); _frm1.pack(anchor="w", pady=(0, 4))
        tk.Label(_frm1, text="🚨 Freio: loss em stake ≥ R$",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9)).pack(side="left")
        self.entry_neural_brake = ttk.Entry(_frm1, width=6)
        self.entry_neural_brake.insert(0, self.user_config.get("neural_brake_min_stake", "8.00"))
        self.entry_neural_brake.pack(side="left", padx=(4, 8))
        self.input_widgets.append(self.entry_neural_brake)
        self.lockable_widgets.append(self.entry_neural_brake)
        tk.Label(_frm1,
                 text="→ desce 1 nível na próxima entrada",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8, "italic")).pack(side="left")

        # ── Melhoria #2: ICO Escalonado ───────────────────────────────────────
        tk.Label(_nf,
                 text="🎯 ICO Escalonado: exige sinal mais forte para apostas maiores "
                      "(R$8 → ICO ≥ 0.72 | R$16 → ICO ≥ 0.80) — ativo automaticamente com o ICO.",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), wraplength=420, justify="left"
                 ).pack(anchor="w", pady=(0, 4))

        # ── NOVO: Votação para Bote Máximo ────────────────────────────────────
        _frm_vote = tk.Frame(_nf, bg=c["bg_card"]); _frm_vote.pack(anchor="w", pady=(0, 4))
        self.var_neural_bote_vote = tk.BooleanVar(
            value=bool(self.user_config.get("neural_bote_maximo_vote", True)))
        _chk_vote = ttk.Checkbutton(
            _frm_vote,
            text="🗳️ Votação Bote Máximo: exige maioria de 7 indicadores para entrar na stake máxima",
            variable=self.var_neural_bote_vote)
        _chk_vote.pack(side="left")
        self.input_widgets.append(_chk_vote)
        self.lockable_widgets.append(_chk_vote)
        tk.Label(_nf,
                 text="   ↳ RSI | MACD | EMA 9/21 | PSAR | Bollinger | Estocástico | ADX — "
                      "se a maioria votar contra a direção, o Bote Máximo é bloqueado.",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), wraplength=420, justify="left"
                 ).pack(anchor="w", pady=(0, 4))

        # ── Melhoria #3: Cofre de Lucro ───────────────────────────────────────
        _frm3 = tk.Frame(_nf, bg=c["bg_card"]); _frm3.pack(anchor="w", pady=(0, 4))
        self.var_neural_profit_safe = tk.BooleanVar(
            value=bool(self.user_config.get("neural_profit_safe", True)))
        _chk_safe = ttk.Checkbutton(_frm3, text="🏦 Cofre de Lucro: trava no mínimo se P&L cair R$",
                                     variable=self.var_neural_profit_safe)
        _chk_safe.pack(side="left")
        self.input_widgets.append(_chk_safe)
        self.lockable_widgets.append(_chk_safe)
        self.entry_neural_safe_drop = ttk.Entry(_frm3, width=6)
        self.entry_neural_safe_drop.insert(0, self.user_config.get("neural_profit_safe_drop", "15.00"))
        self.entry_neural_safe_drop.pack(side="left", padx=(4, 8))
        self.input_widgets.append(self.entry_neural_safe_drop)
        self.lockable_widgets.append(self.entry_neural_safe_drop)
        tk.Label(_frm3,
                 text="do pico da sessão",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 8, "italic")).pack(side="left")

        self.lbl_neural_status = tk.Label(
            _nf, text="🧠 Aguardando início...",
            bg=c["bg_card"], fg=c["secondary"],
            font=("Segoe UI", 9, "bold"))
        self.lbl_neural_status.pack(anchor="w", pady=(8, 0))

        # Protocolo Neural V2 removido da UI. Campos antigos continuam com
        # defaults internos apenas para compatibilidade de config legada.

        # Aplica visibilidade inicial conforme management salvo
        self._on_mgmt_change()

        # ── Aba 5: Avançado ───────────────────────────────────────────────────
        tab_adv = ttk.Frame(self.notebook, padding=12)
        self.notebook.add(tab_adv, text=" ⚙️ Avançado ")

        adv_lbl = dict(bg=c["bg_card"], fg=c["text_main"])

        # ── FIX UI-LITE: Toggle de Modo Performance ──────────────────────────
        # Por padrão suprime atualizações de painéis (BUSTERS/HYDRA/Neural status)
        # que causam jank ao operar. Usuário pode reativar para diagnóstico.
        f_perf = tk.LabelFrame(tab_adv, text="🚀 Performance da UI",
                                bg=c["bg_card"], fg=c["primary"],
                                font=("Segoe UI", 9, "bold"), padx=8, pady=6)
        f_perf.pack(fill="x", pady=6)
        if not hasattr(self, "ui_panels_enabled"):
            self.ui_panels_enabled = tk.BooleanVar(value=False)  # default: desligado
        _chk_panels = ttk.Checkbutton(
            f_perf,
            text="Habilitar painéis de status em tempo real (BUSTERS/HYDRA/Neural)",
            variable=self.ui_panels_enabled)
        _chk_panels.grid(row=0, column=0, sticky="w", columnspan=3)
        tk.Label(f_perf,
                 text="⚠️ Desligado por padrão para UI fluida durante operação. "
                      "Ligue apenas para diagnóstico — pode causar lentidão visível.",
                 wraplength=520, justify="left", font=("Segoe UI", 8),
                 bg=c["bg_card"], fg=c["text_muted"]).grid(
            row=1, column=0, sticky="w", columnspan=3, pady=(4, 0))

        # Agendador
        f_sched = tk.LabelFrame(tab_adv, text="⏰ Agendador de Início",
                                 bg=c["bg_card"], fg=c["primary"],
                                 font=("Segoe UI", 9, "bold"), padx=8, pady=6)
        f_sched.pack(fill="x", pady=6)
        _chk_sch = ttk.Checkbutton(f_sched, text="Ativar agendador",
                        variable=self.use_scheduler)
        _chk_sch.grid(row=0, column=0, sticky="w")
        self.lockable_widgets.append(_chk_sch)
        tk.Label(f_sched, text="Horário (HH:MM):", **adv_lbl).grid(row=0, column=1, sticky="w", padx=8)
        ttk.Entry(f_sched, textvariable=self.scheduler_start_time, width=8).grid(
            row=0, column=2, sticky="w", pady=3)

        # ── Modo Segundo Plano ────────────────────────────────────────────────
        _chk_bg = ttk.Checkbutton(f_sched,
            text="🌙 Modo Segundo Plano (ocultar janela até o horário agendado)",
            variable=self.use_background_mode)
        _chk_bg.grid(row=1, column=0, columnspan=4, sticky="w", pady=(4, 0))
        self.lockable_widgets.append(_chk_bg)
        tk.Label(f_sched,
                 text="  A janela some da tela e da barra de tarefas. Um mini-indicador fica visível\n"
                      "  no canto da tela mostrando o horário agendado e o countdown. Ao chegar\n"
                      "  no horário, a janela volta automaticamente e o robô inicia.",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic"), justify="left"
                 ).grid(row=2, column=0, columnspan=4, sticky="w", padx=4, pady=(2, 0))
        ttk.Button(f_sched, text="🌙 Ir para Segundo Plano Agora",
                   command=self._go_background
                   ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))

        # ── Fechar robô ao atingir Stop ───────────────────────────────────────
        f_close_stop = tk.LabelFrame(tab_adv, text="🚪 Encerrar Robô ao Atingir Stop",
                                      bg=c["bg_card"], fg=c["primary"],
                                      font=("Segoe UI", 9, "bold"), padx=8, pady=6)
        f_close_stop.pack(fill="x", pady=(0, 6))

        _chk_csw = ttk.Checkbutton(f_close_stop,
                                    text="🏆 Fechar o robô ao bater Stop Win",
                                    variable=self.close_on_stop_win)
        _chk_csw.grid(row=0, column=0, sticky="w", pady=2)

        _chk_csl = ttk.Checkbutton(f_close_stop,
                                    text="🛑 Fechar o robô ao bater Stop Loss",
                                    variable=self.close_on_stop_loss)
        _chk_csl.grid(row=1, column=0, sticky="w", pady=2)

        tk.Label(f_close_stop,
                 text="  Salva config, aguarda 3s exibindo o resultado e fecha o programa.",
                 bg=c["bg_card"], fg=c["text_muted"],
                 font=("Segoe UI", 7, "italic")).grid(row=2, column=0, sticky="w", padx=4)

        # Relatório diário
        f_report = tk.LabelFrame(tab_adv, text="📅 Relatório Diário Telegram",
                                  bg=c["bg_card"], fg=c["primary"],
                                  font=("Segoe UI", 9, "bold"), padx=8, pady=6)
        f_report.pack(fill="x", pady=4)
        _chk_rep = ttk.Checkbutton(f_report, text="Enviar relatório diário",
                        variable=self.use_daily_report)
        _chk_rep.grid(row=0, column=0, sticky="w")
        self.lockable_widgets.append(_chk_rep)
        tk.Label(f_report, text="Horário:", **adv_lbl).grid(row=0, column=1, sticky="w", padx=8)
        ttk.Entry(f_report, textvariable=self.daily_report_time, width=8).grid(
            row=0, column=2, sticky="w")

        # PIN
        f_pin = tk.LabelFrame(tab_adv, text="🔒 PIN de Segurança",
                               bg=c["bg_card"], fg=c["primary"],
                               font=("Segoe UI", 9, "bold"), padx=8, pady=6)
        f_pin.pack(fill="x", pady=4)
        _chk_pin = ttk.Checkbutton(f_pin, text="Ativar bloqueio por PIN",
                        variable=self.use_pin_lock)
        _chk_pin.grid(row=0, column=0, sticky="w")
        self.lockable_widgets.append(_chk_pin)
        ttk.Button(f_pin, text="Definir PIN",
                   command=lambda: self.show_pin_dialog(
                       on_success=lambda: None, mode="set")
                   ).grid(row=0, column=1, sticky="w", padx=8)

    def _build_dashboard(self, parent):
        """Painel direito: cards de métricas, barra de risco, streak e botões."""
        c = self.colors

        # ── Dashboard: frame de métricas + função _card ─────────────────────
        f_stats = tk.Frame(parent, bg=c["bg_main"])
        f_stats.grid(row=0, column=0, sticky="ew", padx=6, pady=4)
        for _ci in range(3):
            f_stats.columnconfigure(_ci, weight=1)

        def _card(row, col, title, value, color, size=24):
            """Cria um card de métrica na grade f_stats."""
            f = tk.Frame(f_stats, bg=c["bg_card"],
                         highlightbackground=c["border"], highlightthickness=1)
            f.grid(row=row, column=col, sticky="ew", padx=3, pady=2, ipadx=6, ipady=4)
            tk.Label(f, text=title, font=("Segoe UI", 7),
                     bg=c["bg_card"], fg=c["text_muted"]).pack(pady=(2, 0))
            lbl = tk.Label(f, text=value, font=("Consolas", size, "bold"),
                           bg=c["bg_card"], fg=color)
            lbl.pack(pady=(0, 2))
            return lbl

        # ── Linha 1: métricas financeiras principais ──────────────────────────
        self.lbl_balance    = _card(0, 0, "💰 Saldo",        "$0.00",   c["text_main"])
        self.lbl_profit     = _card(0, 1, "📈 Lucro Sessão", "$0.00",   c["success"])
        self.lbl_score      = _card(0, 2, "🏆 Placar W×L",   "0 × 0",   c["primary"])

        # ── Linha 2: desempenho ───────────────────────────────────────────────
        self.lbl_assertivity = _card(1, 0, "🎯 Assertividade", "0.0%",    c["secondary"])
        self.lbl_timer       = _card(1, 1, "⏱️ Tempo Online",  "00:00:00", c["text_main"], size=20)
        self.lbl_max_gale    = _card(1, 2, "⚡ Max Gale",      "0",        c["warning"])
        try:
            _mgale_frame = self.lbl_max_gale.master
            self.lbl_max_gale_title = [w for w in _mgale_frame.winfo_children()
                                       if w is not self.lbl_max_gale][0]
        except Exception:
            self.lbl_max_gale_title = None

        # ── Linha 3: métricas adicionais ─────────────────────────────────────
        self.lbl_ops_total   = _card(2, 0, "📋 Ops Sessão",   "0",        c["text_main"], size=22)
        self.lbl_roi_pct     = _card(2, 1, "📊 ROI Sessão",   "0.00%",    c["secondary"], size=22)
        self.lbl_streak_now  = _card(2, 2, "🔥 Sequência",    "—",        c["text_main"], size=22)

        # ── Barra de risco (stop loss / stop win progress) ────────────────────
        risk_bar_card = tk.Frame(parent, bg=c["bg_card"],
                                  highlightbackground=c["border"], highlightthickness=1)
        risk_bar_card.grid(row=1, column=0, sticky="ew", padx=6, pady=(0, 2), ipady=4)

        risk_top = tk.Frame(risk_bar_card, bg=c["bg_card"])
        risk_top.pack(fill="x", padx=10, pady=(4, 2))
        tk.Label(risk_top, text="📉 Stop Loss", font=("Segoe UI", 8),
                 bg=c["bg_card"], fg=c["danger"]).pack(side="left")
        self.lbl_risk_sl    = tk.Label(risk_top, text="R$0.00 / —",
                 font=("Segoe UI", 8, "bold"), bg=c["bg_card"], fg=c["danger"])
        self.lbl_risk_sl.pack(side="left", padx=6)
        tk.Label(risk_top, text="|", bg=c["bg_card"], fg=c["border"]).pack(side="left")
        tk.Label(risk_top, text="🏆 Stop Win", font=("Segoe UI", 8),
                 bg=c["bg_card"], fg=c["success"]).pack(side="left", padx=(6, 0))
        self.lbl_risk_sw    = tk.Label(risk_top, text="R$0.00 / —",
                 font=("Segoe UI", 8, "bold"), bg=c["bg_card"], fg=c["success"])
        self.lbl_risk_sw.pack(side="left", padx=6)
        self.lbl_risk_pct   = tk.Label(risk_top, text="",
                 font=("Segoe UI", 8), bg=c["bg_card"], fg=c["text_muted"])
        self.lbl_risk_pct.pack(side="right")

        # Canvas progress bar
        self.risk_canvas = tk.Canvas(risk_bar_card, height=8, bg=c["bg_lighter"],
                                      highlightthickness=0)
        self.risk_canvas.pack(fill="x", padx=10, pady=(0, 4))
        self._risk_bar_green = self.risk_canvas.create_rectangle(0, 0, 0, 8,
                                                                   fill=c["success"], width=0)
        self._risk_bar_red   = self.risk_canvas.create_rectangle(0, 0, 0, 8,
                                                                   fill=c["danger"], width=0)
        self.risk_canvas.bind("<Configure>", lambda e: self._update_risk_bar())

        # ── Streak bar ────────────────────────────────────────────────────────
        self.streak_card = tk.Frame(parent, bg=c["bg_card"],
                                     highlightbackground=c["border"], highlightthickness=1)
        self.streak_card.grid(row=2, column=0, sticky="ew", padx=6, pady=(0, 4), ipady=4)

        streak_inner = tk.Frame(self.streak_card, bg=c["bg_card"])
        streak_inner.pack(fill="x", padx=6)
        tk.Label(streak_inner, text="Sequência:",
                 font=("Segoe UI", 8), bg=c["bg_card"], fg=c["text_muted"]
                 ).pack(side="left", padx=4)
        self.streak_canvas = tk.Canvas(streak_inner, bg=c["bg_card"],
                                        height=20, width=220, highlightthickness=0)
        self.streak_canvas.pack(side="left", padx=4)
        self.lbl_streak_alert = tk.Label(streak_inner, text="",
                                          font=("Segoe UI", 8, "bold"),
                                          bg=c["bg_card"], fg=c["warning"])
        self.lbl_streak_alert.pack(side="left", padx=4)

        # ── Botões Start/Stop/Pause ───────────────────────────────────────────
        btn_bar = tk.Frame(parent, bg=c["bg_main"])
        btn_bar.grid(row=3, column=0, sticky="ew", padx=6, pady=(0, 4))

        self.btn_start = ttk.Button(btn_bar, text="▶  INICIAR",
                                     style="Start.TButton",
                                     command=self.start_bot, state="disabled")
        self.btn_start.pack(side="left", fill="x", expand=True, padx=4)

        self.btn_pause = ttk.Button(btn_bar, text="⏸  Pausar",
                                     command=self.toggle_pause, state="disabled")
        self.btn_pause.pack(side="left", padx=4, ipadx=10)

        self.btn_stop = ttk.Button(btn_bar, text="⏹  PARAR",
                                    style="Stop.TButton",
                                    command=self.stop_bot, state="disabled")
        self.btn_stop.pack(side="left", fill="x", expand=True, padx=4)

        # Modo privacidade
        tk.Button(btn_bar, text="👁️", bg=c["bg_lighter"], fg=c["text_muted"],
                  relief="flat", cursor="hand2", font=("Segoe UI", 12),
                  padx=6, command=self.toggle_privacy).pack(side="left", padx=4)


    def _update_risk_bar(self):
        """Atualiza a barra visual de risco (progresso stop loss / stop win)."""
        try:
            w = self.risk_canvas.winfo_width()
            if w < 10:
                return
            # Limpa
            self.risk_canvas.coords(self._risk_bar_green, 0, 0, 0, 8)
            self.risk_canvas.coords(self._risk_bar_red,   w, 0, w, 8)

            try:
                sl  = abs(float(self.entry_stop_loss.get()))
                sw  = abs(float(self.entry_stop_win.get()))
                pnl = self.profit_session
            except Exception:
                return

            total = sl + sw
            if total <= 0:
                return

            if pnl >= 0:
                # Progresso positivo (verde da esquerda)
                ratio = min(pnl / sw, 1.0) if sw > 0 else 0
                x2 = int(w * ratio)
                self.risk_canvas.coords(self._risk_bar_green, 0, 0, x2, 8)
                self.lbl_risk_sw.config(text=f"+${pnl:.2f} / +${sw:.2f}")
                self.lbl_risk_sl.config(text=f"R$0.00 / -${sl:.2f}")
                pct = ratio * 100
                self.lbl_risk_pct.config(text=f"{pct:.0f}% da meta")
            else:
                # Progresso negativo (vermelho da direita)
                ratio = min(abs(pnl) / sl, 1.0) if sl > 0 else 0
                x1 = int(w * (1 - ratio))
                self.risk_canvas.coords(self._risk_bar_red, x1, 0, w, 8)
                self.lbl_risk_sl.config(text=f"-${abs(pnl):.2f} / -${sl:.2f}")
                self.lbl_risk_sw.config(text=f"R$0.00 / +${sw:.2f}")
                pct = ratio * 100
                self.lbl_risk_pct.config(text=f"{pct:.0f}% do stop")
        except Exception:
            pass

    # ── ÁREA DE INFORMAÇÕES (tabs inferiores) ─────────────────────────────────

    def _build_info_area(self, parent):
        c = self.colors
        nb = ttk.Notebook(parent)
        nb.grid(row=4, column=0, sticky="nsew", padx=2, pady=2)
        parent.rowconfigure(4, weight=1)
        self._info_tabs = nb
        # Atualiza gráfico e analytics ao abrir as respectivas abas
        nb.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        # Histórico
        f_table = tk.Frame(nb, bg=c["bg_card"])
        nb.add(f_table, text=" 📋 Histórico ")

        # ── Toolbar de filtros ─────────────────────────────────────────────
        hist_tb = tk.Frame(f_table, bg=c["bg_card"])
        hist_tb.pack(fill="x", padx=6, pady=(6, 2))

        tk.Label(hist_tb, text="Filtrar:", font=("Segoe UI", 8),
                 bg=c["bg_card"], fg=c["text_muted"]).pack(side="left", padx=(0, 4))

        self._hist_filter = tk.StringVar(value="Todos")

        def _apply_hist_filter(mode):
            self._hist_filter.set(mode)
            self._filter_history_table(mode)
            for k, btn in self._hist_filter_btns.items():
                if k == mode:
                    btn.config(bg=c["primary"], fg="white")
                else:
                    btn.config(bg=c["bg_lighter"], fg=c["text_muted"])

        self._hist_filter_btns = {}
        for f_name in ["Todos", "WIN", "LOSS", "Hoje"]:
            b = tk.Button(hist_tb, text=f_name, font=("Segoe UI", 8),
                          bg=c["primary"] if f_name == "Todos" else c["bg_lighter"],
                          fg="white" if f_name == "Todos" else c["text_muted"],
                          relief="flat", cursor="hand2", padx=8, pady=2,
                          command=lambda m=f_name: _apply_hist_filter(m))
            b.pack(side="left", padx=2)
            self._hist_filter_btns[f_name] = b

        # Botão exportar
        tk.Button(hist_tb, text="💾 Exportar CSV", font=("Segoe UI", 8),
                  bg=c["bg_lighter"], fg=c["text_muted"],
                  relief="flat", cursor="hand2", padx=6,
                  command=self._export_history_csv).pack(side="right", padx=4)

        # Botão limpar
        tk.Button(hist_tb, text="🗑️ Limpar", font=("Segoe UI", 8),
                  bg=c["bg_lighter"], fg=c["text_muted"],
                  relief="flat", cursor="hand2", padx=6,
                  command=lambda: [self.tree.delete(*self.tree.get_children()),
                                   self.session_trades.clear()]
                  ).pack(side="right", padx=2)

        # ── Treeview ──────────────────────────────────────────────────────
        tree_frame = tk.Frame(f_table, bg=c["bg_card"])
        tree_frame.pack(fill="both", expand=True)

        cols = ("hora", "ativo", "direcao", "resultado", "lucro", "info")
        self.tree = ttk.Treeview(tree_frame, columns=cols, show="headings")
        for col, hdr_txt, w in [("hora","Hora",75), ("ativo","Ativo",100),
                             ("direcao","Ordem",70), ("resultado","Status",80),
                             ("lucro","Lucro",85), ("info","Detalhes",260)]:
            self.tree.heading(col, text=hdr_txt)
            self.tree.column(col, width=w, anchor="center")
        self.tree.column("info", anchor="w")
        sc = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscroll=sc.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sc.pack(side="right", fill="y")
        self.tree.tag_configure("win",  background="#1b5e20", foreground="white")
        self.tree.tag_configure("loss", background="#6d1414", foreground="white")
        self.tree.tag_configure("empate", background="#1a3020", foreground="#ffcc44")  # FIX BUG-UI-C: tag para EMPATE
        self.tree.tag_configure("win_faded",  background="#143820", foreground="#aaaaaa")
        self.tree.tag_configure("loss_faded", background="#3d1010", foreground="#aaaaaa")

        # ── Footer de totais ───────────────────────────────────────────────
        hist_footer = tk.Frame(f_table, bg=c["bg_lighter"], pady=4)
        hist_footer.pack(fill="x")

        def _ft(text, color=None):
            lbl = tk.Label(hist_footer, text=text, font=("Consolas", 8, "bold"),
                           bg=c["bg_lighter"], fg=color or c["text_muted"])
            lbl.pack(side="left", padx=8)
            return lbl

        tk.Label(hist_footer, text="Sessão:", font=("Segoe UI", 8),
                 bg=c["bg_lighter"], fg=c["text_muted"]).pack(side="left", padx=(8, 4))
        self._hist_ft_ops    = _ft("0 ops")
        self._hist_ft_wins   = _ft("0W", c["success"])
        self._hist_ft_losses = _ft("0L", c["danger"])
        self._hist_ft_wr     = _ft("0.0%", c["secondary"])
        tk.Label(hist_footer, text="|", bg=c["bg_lighter"],
                 fg=c["border"]).pack(side="left", padx=4)
        self._hist_ft_pnl    = _ft("P&L: $0.00")

        # ── Logs ─────────────────────────────────────────────────────────────
        f_log = tk.Frame(nb, bg=c["bg_card"])
        nb.add(f_log, text=" 📋 Logs ")

        # Toolbar de logs
        log_tb = tk.Frame(f_log, bg="#0e0e1a", pady=4)
        log_tb.pack(fill="x")

        # Filtros de nível
        self._log_filter_level = tk.StringVar(value="TODOS")
        tk.Label(log_tb, text="Nível:", font=("Segoe UI", 8),
                 bg="#0e0e1a", fg="#666688").pack(side="left", padx=(8, 4))

        self._log_level_btns = {}
        _level_defs = [("TODOS", "#556"), ("INFO", "cyan"), ("SUCCESS", "#00e676"),
                       ("WARN", "yellow"), ("ERROR", "#ff5252")]
        for lvl, col_lvl in _level_defs:
            b = tk.Button(log_tb, text=lvl, font=("Consolas", 7, "bold"),
                          bg="#1a1a2a", fg=col_lvl, relief="flat", cursor="hand2",
                          padx=6, pady=1,
                          command=lambda l=lvl: self._set_log_filter(l))
            b.pack(side="left", padx=1)
            self._log_level_btns[lvl] = b
        self._log_level_btns["TODOS"].config(bg="#3a3a60")

        # Separador
        tk.Label(log_tb, text=" | ", bg="#0e0e1a", fg="#333").pack(side="left")

        # Campo de busca
        tk.Label(log_tb, text="🔍", bg="#0e0e1a", fg="#666").pack(side="left")
        self._log_search_var = tk.StringVar()
        self._log_search_var.trace_add("write", self._on_log_search_change)
        log_search_entry = tk.Entry(log_tb, textvariable=self._log_search_var,
                                     bg="#1a1a2a", fg="white", insertbackground="white",
                                     relief="flat", font=("Consolas", 8), width=18)
        log_search_entry.pack(side="left", padx=4, ipady=2)

        # Auto-scroll toggle
        self._log_autoscroll = tk.BooleanVar(value=True)
        tk.Checkbutton(log_tb, text="Auto-scroll", variable=self._log_autoscroll,
                       bg="#0e0e1a", fg="#888", selectcolor="#222",
                       font=("Segoe UI", 8), activebackground="#0e0e1a"
                       ).pack(side="left", padx=6)

        # Modo Debug: quando desligado (padrão), oculta mensagens técnicas
        # (nomes de função, erros de rede/thread/websocket) do log — mostra
        # só o que importa para operar. Quando ligado, mostra tudo.
        tk.Checkbutton(log_tb, text="🐞 Modo Debug", variable=self.debug_mode,
                       bg="#0e0e1a", fg="#888", selectcolor="#222",
                       font=("Segoe UI", 8), activebackground="#0e0e1a",
                       command=self._toggle_debug_mode
                       ).pack(side="left", padx=6)

        # Botão limpar
        tk.Button(log_tb, text="Copiar", font=("Segoe UI", 8),
                  bg="#1a1a2a", fg="#888", relief="flat", cursor="hand2", padx=6,
                  command=lambda: self._copy_logs_to_clipboard(False)).pack(side="right", padx=(0, 4))
        tk.Button(log_tb, text="Copiar tudo", font=("Segoe UI", 8),
                  bg="#1a1a2a", fg="#888", relief="flat", cursor="hand2", padx=6,
                  command=lambda: self._copy_logs_to_clipboard(True)).pack(side="right", padx=(0, 4))

        tk.Button(log_tb, text="🗑️ Limpar", font=("Segoe UI", 8),
                  bg="#1a1a2a", fg="#888", relief="flat", cursor="hand2", padx=6,
                  command=self._clear_logs).pack(side="right", padx=8)

        # Contador de linhas
        self._log_count_lbl = tk.Label(log_tb, text="0 linhas",
                 font=("Segoe UI", 7), bg="#0e0e1a", fg="#444")
        self._log_count_lbl.pack(side="right", padx=4)

        # Widget de texto
        # FIX UI-SPEED: estado NORMAL permanente elimina 2 configure(state) por flush.
        # configure(state=disabled/normal) e caro no Tk: recalcula estilo completo.
        # Mantemos em normal e bloqueamos edicao via binding de eventos (sem custo).
        self.txt_log = scrolledtext.ScrolledText(f_log, height=8, state="normal",
                                                  font=("Consolas", 9), bg="#0d0d15",
                                                  fg="#ccc", relief="flat",
                                                  undo=False, autoseparators=False)
        self.txt_log.pack(fill="both", expand=True)
        # Bloqueia edicao sem usar state=disabled (que e caro a cada flush).
        self.txt_log.bind("<Key>", self._on_log_key)
        self.txt_log.bind("<Control-c>", self._copy_selected_log)
        self.txt_log.bind("<Control-C>", self._copy_selected_log)
        self.txt_log.bind("<Control-a>", self._select_all_log)
        self.txt_log.bind("<Control-A>", self._select_all_log)
        for _ev in ("<BackSpace>", "<Delete>", "<Control-v>", "<Control-x>", "<Control-z>"):
            self.txt_log.bind(_ev, lambda e: "break")
        self.txt_log.tag_config("INFO",     foreground="cyan")
        self.txt_log.tag_config("WARN",     foreground="yellow")
        self.txt_log.tag_config("ERROR",    foreground="#ff5252")
        self.txt_log.tag_config("SUCCESS",  foreground="#00e676")
        self.txt_log.tag_config("ANALYSIS", foreground="#d1c4e9")
        self.txt_log.tag_config("DEBUG",    foreground="#757575")
        self.txt_log.tag_config("HIDDEN",   elide=True)

        # ── Dashboard de Estratégias ──────────────────────────────────────────
        f_strat = tk.Frame(nb, bg=c["bg_card"])
        nb.add(f_strat, text=" 🧠 Estratégias ")

        # Cabeçalho
        hdr = tk.Frame(f_strat, bg=c["bg_card"])
        hdr.pack(fill="x", padx=8, pady=(8, 4))
        tk.Label(hdr, text="🧠 Performance por Estratégia — Todas as Sessões",
                 font=("Segoe UI", 10, "bold"),
                 bg=c["bg_card"], fg=c["primary"]).pack(side="left")
        tk.Button(hdr, text="🗑️ Zerar Histórico",
                  bg=c["bg_lighter"], fg=c["text_muted"],
                  relief="flat", cursor="hand2", font=("Segoe UI", 9), padx=6,
                  command=self._clear_strategy_dashboard_all
                  ).pack(side="right", padx=4)
        tk.Button(hdr, text="📋 Sessão Atual",
                  bg=c["bg_lighter"], fg=c["text_muted"],
                  relief="flat", cursor="hand2", font=("Segoe UI", 9), padx=6,
                  command=self._clear_strategy_dashboard
                  ).pack(side="right", padx=4)

        # Treeview
        strat_cols = ("estrategia", "confluencias", "gerenciamento", "wins", "losses", "total", "assertividade")
        self.tree_strat = ttk.Treeview(f_strat, columns=strat_cols, show="headings",
                                        selectmode="none")
        for col, hdr_txt, w, anchor in [
            ("estrategia",    "Estratégia",      180, "w"),
            ("confluencias",  "Confluências",    260, "w"),  # FIX: aumentado para não cortar
            ("gerenciamento", "Gerenciamento",   100, "center"),
            ("wins",          "✅ Wins",           55, "center"),
            ("losses",        "❌ Losses",          55, "center"),
            ("total",         "Total",             50, "center"),
            ("assertividade", "Assertividade",    100, "center"),
        ]:
            self.tree_strat.heading(col, text=hdr_txt,
                                     command=lambda c=col: self._sort_strat_tree(c))
            self.tree_strat.column(col, width=w, anchor=anchor, minwidth=40)
        # FIX: permite que a coluna confluências se estique quando há espaço
        self.tree_strat.column("confluencias", stretch=True)

        sc_strat = ttk.Scrollbar(f_strat, orient="vertical", command=self.tree_strat.yview)
        self.tree_strat.configure(yscroll=sc_strat.set)
        self.tree_strat.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=(0, 8))
        sc_strat.pack(side="right", fill="y", pady=(0, 8))

        # Tooltip — mostra confluências completas ao passar o mouse
        _TreeviewTooltip(self.tree_strat)

        # Tags de cor por desempenho
        self.tree_strat.tag_configure("strat_win",  background="#1a3d1a", foreground="#00e676")
        self.tree_strat.tag_configure("strat_ok",   background="#1e1e2e", foreground="#ffab00")
        self.tree_strat.tag_configure("strat_loss", background="#3d1a1a", foreground="#ff5252")

        # Legenda
        leg = tk.Frame(f_strat, bg=c["bg_card"])
        leg.pack(fill="x", padx=8, pady=(0, 6))
        for txt, fg in [("≥60%: Ótimo", "#00e676"), ("50-59%: Ok", "#ffab00"), ("<50%: Ruim", "#ff5252")]:
            tk.Label(leg, text=f"■ {txt}", font=("Segoe UI", 8),
                     bg=c["bg_card"], fg=fg).pack(side="left", padx=8)

        self._strat_sort_col = None
        self._strat_sort_rev = False

        # Gráfico Saldo + Stats
        f_graph = tk.Frame(nb, bg=c["bg_card"])
        nb.add(f_graph, text=" 📊 Gráfico & Stats ")

        # ── Aba: 🎯 Inteligência ───────────────────────────────────────────────
        f_live = tk.Frame(nb, bg=c["bg_card"])
        nb.add(f_live, text=" 🏆 Top Ativos ")
        f_live.columnconfigure(0, weight=1)
        f_live.columnconfigure(1, weight=0)
        f_live.rowconfigure(0, weight=1)

        # ── Widgets ocultos requeridos por outros métodos ──────────────────
        _ghost = tk.Frame(f_live)  # frame fantasma invisível
        self.lbl_live_asset   = tk.Label(_ghost)
        self.lbl_live_dir     = tk.Label(_ghost)
        self.lbl_live_result  = tk.Label(_ghost)
        self._live_profit_lbl = tk.Label(_ghost)
        self._live_strat_lbl  = tk.Label(_ghost)
        self._live_amount_lbl = tk.Label(_ghost)
        self._live_time_lbl   = tk.Label(_ghost)
        self.live_canvas      = tk.Canvas(_ghost, width=1, height=1)
        self._live_mgmt_lbl   = tk.Label(_ghost)
        self._live_phase_lbl  = tk.Label(_ghost)
        _lcols = ("hora","ativo","dir","res","lucro","gestão")
        self._live_tree = ttk.Treeview(_ghost, columns=_lcols, show="headings")
        self._live_entries = []

        # ── Painel esquerdo: Ranking de Ativos ────────────────────────────
        intel_left = tk.Frame(f_live, bg=c["bg_card"])
        intel_left.grid(row=0, column=0, sticky="nsew", padx=(6,2), pady=6)
        intel_left.columnconfigure(0, weight=1)
        intel_left.rowconfigure(1, weight=1)
        intel_left.rowconfigure(3, weight=1)

        # Cabeçalho
        _il_hdr = tk.Frame(intel_left, bg=c["primary"])
        _il_hdr.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0,4))
        tk.Label(_il_hdr, text="🏆  Top Ativos — Sessão Atual",
                 font=("Segoe UI", 10, "bold"),
                 bg=c["primary"], fg="white").pack(side="left", padx=10, pady=5)
        ttk.Button(_il_hdr, text="🔄",
                   command=self._refresh_intel_ranking,
                   width=3).pack(side="right", padx=6, pady=2)

        # Tabela ranking principal
        _rcols = ("pos","ativo","ops","wr","streak","pnl","rec")
        self._intel_tree = ttk.Treeview(intel_left, columns=_rcols,
                                         show="headings", height=12)
        for col, hdr, w in [
            ("pos",    "#",          30),
            ("ativo",  "Ativo",     130),
            ("ops",    "Ops",        40),
            ("wr",     "WR %",       65),
            ("streak", "Streq.",     55),
            ("pnl",    "P&L",        80),
            ("rec",    "Recomend.", 120),
        ]:
            self._intel_tree.heading(col, text=hdr)
            self._intel_tree.column(col, width=w, anchor="center")
        self._intel_tree.column("ativo", anchor="w")
        self._intel_tree.column("rec",   anchor="w")
        _isc = ttk.Scrollbar(intel_left, orient="vertical",
                              command=self._intel_tree.yview)
        self._intel_tree.configure(yscroll=_isc.set)
        self._intel_tree.grid(row=1, column=0, sticky="nsew")
        _isc.grid(row=1, column=1, sticky="ns")
        self._intel_tree.tag_configure("itop",    background="#143820", foreground="#00e676")
        self._intel_tree.tag_configure("iok",     background="#1e1e00", foreground="#ffab00")
        self._intel_tree.tag_configure("ibad",    background="#3d1010", foreground="#ff5252")
        self._intel_tree.tag_configure("ineutral",background="#181826", foreground="#aaaacc")

        # Tabela ranking histórico (catalogador)
        tk.Label(intel_left, text="📚  Ranking Histórico (Catalogador — todas as sessões)",
                 font=("Segoe UI", 9, "bold"),
                 bg=c["bg_card"], fg=c["primary"]
                 ).grid(row=2, column=0, columnspan=2, sticky="w", padx=4, pady=(10,4))

        _hcols = ("ativo","ops","wr","pnl_avg","rec")
        self._intel_hist_tree = ttk.Treeview(intel_left, columns=_hcols,
                                              show="headings", height=6)
        for col, hdr, w in [
            ("ativo",   "Ativo",      130),
            ("ops",     "Ops",         45),
            ("wr",      "WR %",        65),
            ("pnl_avg", "P&L méd.",    80),
            ("rec",     "Prioridade", 110),
        ]:
            self._intel_hist_tree.heading(col, text=hdr)
            self._intel_hist_tree.column(col, width=w, anchor="center")
        self._intel_hist_tree.column("ativo", anchor="w")
        self._intel_hist_tree.column("rec",   anchor="w")
        _ihsc = ttk.Scrollbar(intel_left, orient="vertical",
                               command=self._intel_hist_tree.yview)
        self._intel_hist_tree.configure(yscroll=_ihsc.set)
        self._intel_hist_tree.grid(row=3, column=0, sticky="nsew")
        _ihsc.grid(row=3, column=1, sticky="ns")
        self._intel_hist_tree.tag_configure("itop",    background="#143820", foreground="#00e676")
        self._intel_hist_tree.tag_configure("iok",     background="#1e1e00", foreground="#ffab00")
        self._intel_hist_tree.tag_configure("ibad",    background="#3d1010", foreground="#ff5252")
        self._intel_hist_tree.tag_configure("ineutral",background="#181826", foreground="#aaaacc")

        # ── Painel direito: Recomendações + Controles ─────────────────────
        intel_right = tk.Frame(f_live, bg=c["bg_card"], width=230)
        intel_right.grid(row=0, column=1, sticky="nsew", padx=(2,6), pady=6)
        intel_right.grid_propagate(False)
        intel_right.columnconfigure(0, weight=1)

        # Card: filtro automático Top Ativos
        _pcard = tk.Frame(intel_right, bg=c["bg_lighter"],
                          highlightbackground=c["border"], highlightthickness=1)
        _pcard.pack(fill="x", pady=(0,6))
        tk.Label(_pcard, text="🎯 Filtro Top Ativos",
                 font=("Segoe UI", 9, "bold"),
                 bg=c["primary"], fg="white").pack(fill="x", pady=0)
        tk.Label(_pcard,
                 text="Depois de X operações,\nopera só no ranking da sessão,\npreenchendo o mínimo configurado.",
                 bg=c["bg_lighter"], fg=c["text_muted"],
                 font=("Segoe UI", 8), justify="left").pack(anchor="w", padx=8, pady=(6,2))

        self.var_top_assets_auto = tk.BooleanVar(
            value=bool(self.user_config.get("use_top_assets_filter", False)))
        tk.Checkbutton(_pcard, text="Ativar automático",
                       variable=self.var_top_assets_auto,
                       bg=c["bg_lighter"], fg=c["text_main"],
                       selectcolor=c["bg_lighter"],
                       activebackground=c["bg_lighter"],
                       activeforeground=c["primary"],
                       font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=8, pady=(2, 4))

        def _top_cfg_row(label, attr, key, default):
            row = tk.Frame(_pcard, bg=c["bg_lighter"])
            row.pack(fill="x", padx=8, pady=1)
            tk.Label(row, text=label, bg=c["bg_lighter"],
                     fg=c["text_main"], font=("Segoe UI", 8)).pack(side="left")
            ent = ttk.Entry(row, width=5)
            ent.insert(0, str(self.user_config.get(key, default)))
            ent.pack(side="right")
            setattr(self, attr, ent)
            self.input_widgets.append(ent)
            return ent

        _top_cfg_row("Após ops:", "entry_top_assets_after_ops", "top_assets_after_ops", "30")
        _top_cfg_row("WR alvo %:", "entry_top_assets_min_wr", "top_assets_min_wr", "70")
        _top_cfg_row("Mín. ativos:", "entry_top_assets_min_assets", "top_assets_min_assets", "20")

        self._intel_top_var = tk.StringVar(value=str(self.user_config.get("top_assets_min_assets", "20")))
        ttk.Button(_pcard, text="Aplicar config agora",
                   command=self._apply_top_assets_runtime_config
                   ).pack(fill="x", padx=8, pady=(5,4))
        ttk.Button(_pcard, text="🎯 Aplicar Top N da Sessão",
                   command=self._apply_intel_top_assets
                   ).pack(fill="x", padx=8, pady=(0,4))
        ttk.Button(_pcard, text="📚 Aplicar Top N Histórico",
                   command=self._apply_intel_hist_assets
                   ).pack(fill="x", padx=8, pady=(0,6))

        # Card: Recomendação ao vivo
        _rcard = tk.Frame(intel_right, bg=c["bg_lighter"],
                          highlightbackground=c["border"], highlightthickness=1)
        _rcard.pack(fill="x", pady=(0,6))
        tk.Label(_rcard, text="💡 Recomendação",
                 font=("Segoe UI", 9, "bold"),
                 bg=c["secondary"], fg="white").pack(fill="x")
        self._intel_rec_var = tk.StringVar(value="Sem operações ainda.")
        tk.Label(_rcard, textvariable=self._intel_rec_var,
                 bg=c["bg_lighter"], fg=c["text_main"],
                 font=("Segoe UI", 8), wraplength=210, justify="left"
                 ).pack(anchor="w", padx=8, pady=6)

        # Card: Alertas
        _acard = tk.Frame(intel_right, bg=c["bg_lighter"],
                          highlightbackground=c["border"], highlightthickness=1)
        _acard.pack(fill="x", pady=(0,6))
        tk.Label(_acard, text="⚠️ Alertas",
                 font=("Segoe UI", 9, "bold"),
                 bg=c["warning"], fg="black").pack(fill="x")
        self._intel_alert_var = tk.StringVar(value="—")
        tk.Label(_acard, textvariable=self._intel_alert_var,
                 bg=c["bg_lighter"], fg=c["warning"],
                 font=("Segoe UI", 8, "bold"), wraplength=210, justify="left"
                 ).pack(anchor="w", padx=8, pady=6)

        # Card: Stats resumo sessão
        _scard = tk.Frame(intel_right, bg=c["bg_lighter"],
                          highlightbackground=c["border"], highlightthickness=1)
        _scard.pack(fill="x", pady=(0,6))
        tk.Label(_scard, text="📊 Resumo Sessão",
                 font=("Segoe UI", 9, "bold"),
                 bg=c["bg_card"], fg=c["text_muted"]).pack(fill="x", padx=8, pady=(6,2))

        def _istat(lbl, init, col=None):
            r = tk.Frame(_scard, bg=c["bg_lighter"])
            r.pack(fill="x", padx=8, pady=1)
            tk.Label(r, text=lbl, font=("Segoe UI", 7),
                     bg=c["bg_lighter"], fg=c["text_muted"]).pack(side="left")
            v = tk.Label(r, text=init, font=("Consolas", 8, "bold"),
                         bg=c["bg_lighter"], fg=col or c["text_main"])
            v.pack(side="right")
            return v

        self._il_ops    = _istat("Operações:",  "0")
        self._il_wr     = _istat("Win Rate:",   "0%",   c["secondary"])
        self._il_profit = _istat("Lucro:",      "$0.00",c["success"])
        self._il_best   = _istat("Melhor ativo:","—",   c["success"])
        self._il_worst  = _istat("Evitar:",     "—",    c["danger"])
        tk.Frame(_scard, bg=c["bg_lighter"], height=4).pack()

        ttk.Button(intel_right, text="🔄 Atualizar Top Ativos",
                   command=self._refresh_intel_ranking
                   ).pack(fill="x", padx=4, pady=(4,0))

        # Timer atualização do live_mgmt_lbl (compatibilidade)
        self._tick_live_mgmt()
        # PERF-10: live_canvas redesenhado apenas em _on_trade_result (event-driven).
        # O timer de 100ms anterior redesenhava o canvas 10x/segundo mesmo sem novos dados.
        # Primeiro draw inicial para mostrar o placeholder:
        self.root.after(500, self._redraw_live_entries)

        f_graph.columnconfigure(0, weight=1)
        f_graph.columnconfigure(1, weight=0)
        f_graph.rowconfigure(0, weight=1)

        # ── Painel de stats (direita) ──────────────────────────────────────
        stats_panel = tk.Frame(f_graph, bg=c["bg_card"], width=190,
                                highlightbackground=c["border"], highlightthickness=1)
        stats_panel.grid(row=0, column=1, sticky="nsew", padx=(0, 4), pady=4)
        stats_panel.grid_propagate(False)

        tk.Label(stats_panel, text="📊 Sessão Atual",
                 font=("Segoe UI", 10, "bold"),
                 bg=c["bg_card"], fg=c["primary"]).pack(anchor="w", padx=10, pady=(10, 6))

        ttk.Separator(stats_panel, orient="horizontal").pack(fill="x", padx=8, pady=2)

        def _stat_row(label, initial, color=None):
            row = tk.Frame(stats_panel, bg=c["bg_card"])
            row.pack(fill="x", padx=10, pady=3)
            tk.Label(row, text=label, font=("Segoe UI", 8),
                     bg=c["bg_card"], fg=c["text_muted"], anchor="w"
                     ).pack(side="left")
            lbl = tk.Label(row, text=initial, font=("Consolas", 9, "bold"),
                           bg=c["bg_card"], fg=color or c["text_main"], anchor="e")
            lbl.pack(side="right")
            return lbl

        self.gs_total        = _stat_row("📋 Operações:",     "0")
        self.gs_wins         = _stat_row("✅ Wins:",           "0",    c["success"])
        self.gs_losses       = _stat_row("❌ Losses:",         "0",    c["danger"])
        self.gs_winrate      = _stat_row("🎯 Win Rate:",       "0.0%", c["secondary"])
        ttk.Separator(stats_panel, orient="horizontal").pack(fill="x", padx=8, pady=4)
        self.gs_profit       = _stat_row("💰 Lucro:",          "$0.00",c["success"])
        self.gs_max_profit   = _stat_row("🚀 Máx. Lucro:",     "$0.00",c["success"])
        self.gs_max_loss     = _stat_row("🕳️ Máx. Prejuízo:", "$0.00",c["danger"])
        self.gs_best         = _stat_row("🏅 Melhor Trade:",   "$0.00",c["success"])
        self.gs_worst        = _stat_row("💀 Pior Trade:",     "$0.00",c["danger"])
        self.gs_drawdown     = _stat_row("📉 Max Drawdown:",   "$0.00",c["warning"])
        ttk.Separator(stats_panel, orient="horizontal").pack(fill="x", padx=8, pady=4)
        self.gs_streak_w     = _stat_row("🔥 Max Seguidos W:", "0",    c["success"])
        self.gs_streak_l     = _stat_row("💧 Max Seguidos L:", "0",    c["danger"])
        self.gs_last         = _stat_row("🕐 Última Op:",      "—",    c["text_muted"])
        ttk.Separator(stats_panel, orient="horizontal").pack(fill="x", padx=8, pady=4)
        self.gs_roi          = _stat_row("📈 ROI Sessão:",     "0.0%", c["secondary"])

        # Botão refresh manual
        ttk.Button(stats_panel, text="🔄 Atualizar",
                   command=self._refresh_graph_stats
                   ).pack(fill="x", padx=10, pady=(8, 4))

        # ── Gráfico (esquerda) ────────────────────────────────────────────
        f_chart = tk.Frame(f_graph, bg=c["bg_card"])
        f_chart.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)

        if HAS_MATPLOTLIB:
            self.fig = Figure(facecolor=c["bg_card"])
            self.fig.subplots_adjust(left=0.08, right=0.97, top=0.90, bottom=0.12)
            self.ax = self.fig.add_subplot(111)
            self.ax.set_facecolor(c["bg_lighter"])
            self.ax.set_title("Curva de Lucro da Sessão",
                               color=c["text_main"], fontsize=10, fontweight="bold", pad=8)
            self.ax.set_xlabel("Operação #", color=c["text_muted"], fontsize=8)
            self.ax.set_ylabel("Lucro ($)", color=c["text_muted"], fontsize=8)
            self.ax.grid(color="#3a3a50", linestyle=":", linewidth=0.6, alpha=0.8)
            self.ax.axhline(y=0, color="#666688", linestyle="--", linewidth=1.0, alpha=0.7)
            self.ax.text(0.5, 0.5, "Aguardando operações...",
                         transform=self.ax.transAxes, ha="center", va="center",
                         color=c["text_muted"], fontsize=11, alpha=0.6)
            self.canvas = FigureCanvasTkAgg(self.fig, master=f_chart)
            self.canvas.get_tk_widget().pack(fill="both", expand=True)
            self.canvas.draw_idle()
        else:
            tk.Label(f_chart, text="⚠ Matplotlib não instalado.\npip install matplotlib",
                     bg=c["bg_card"], fg=c["warning"],
                     font=("Segoe UI", 11), justify="center").pack(expand=True)

        # ── Aba: Analytics ────────────────────────────────────────────────────
        # ── Analytics integrado na aba Inteligência ─────────────────
        # Separador visual
        ttk.Separator(f_live, orient="horizontal").grid(
            row=2, column=0, columnspan=2, sticky="ew", padx=6, pady=(6, 2))
        tk.Label(f_live, text="━━  📊 Métricas da Sessão  ━━",
                 bg=c["bg_card"], fg=c["primary"],
                 font=("Segoe UI", 9, "bold")).grid(
            row=3, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 4))
        f_analytics = tk.Frame(f_live, bg=c["bg_card"])
        f_analytics.grid(row=4, column=0, columnspan=2, sticky="nsew", padx=4, pady=2)
        f_live.rowconfigure(4, weight=1)
        f_analytics.columnconfigure(0, weight=1)
        f_analytics.columnconfigure(1, weight=1)
        f_analytics.rowconfigure(0, weight=1)

        # Painel esquerdo: breakdown por ativo
        an_left = tk.Frame(f_analytics, bg=c["bg_card"])
        an_left.grid(row=0, column=0, sticky="nsew", padx=(6, 2), pady=6)
        an_left.columnconfigure(0, weight=1)
        an_left.rowconfigure(1, weight=1)

        tk.Label(an_left, text="🏅 Top Ativos da Sessão",
                 font=("Segoe UI", 9, "bold"), bg=c["bg_card"], fg=c["primary"]
                 ).grid(row=0, column=0, sticky="w", padx=4, pady=(4, 4))

        asset_cols = ("ativo", "ops", "wins", "losses", "wr", "pnl")
        self._an_asset_tree = ttk.Treeview(an_left, columns=asset_cols,
                                            show="headings", height=10)
        for col, hdr_txt, w in [
            ("ativo", "Ativo", 100), ("ops", "Ops", 40),
            ("wins", "W", 35), ("losses", "L", 35),
            ("wr", "WR%", 55), ("pnl", "P&L", 75)
        ]:
            self._an_asset_tree.heading(col, text=hdr_txt,
                command=lambda c_=col: self._sort_analytics_tree(self._an_asset_tree, c_))
            self._an_asset_tree.column(col, width=w, anchor="center")
        self._an_asset_tree.column("ativo", anchor="w")
        an_sc = ttk.Scrollbar(an_left, orient="vertical",
                               command=self._an_asset_tree.yview)
        self._an_asset_tree.configure(yscroll=an_sc.set)
        self._an_asset_tree.grid(row=1, column=0, sticky="nsew")
        an_sc.grid(row=1, column=1, sticky="ns")
        self._an_asset_tree.tag_configure("an_good",  background="#143820", foreground="#00e676")
        self._an_asset_tree.tag_configure("an_ok",    background="#1e1e00", foreground="#ffab00")
        self._an_asset_tree.tag_configure("an_bad",   background="#3d1010", foreground="#ff5252")

        # Breakdown por estratégia
        tk.Label(an_left, text="🧠 Performance por Estratégia",
                 font=("Segoe UI", 9, "bold"), bg=c["bg_card"], fg=c["primary"]
                 ).grid(row=2, column=0, columnspan=2, sticky="w", padx=4, pady=(8, 4))
        an_left.rowconfigure(3, weight=1)
        strat_cols = ("estrategia", "ops", "wr", "pnl")
        self._an_strat_tree = ttk.Treeview(an_left, columns=strat_cols,
                                            show="headings", height=5)
        for col, hdr_txt, w in [
            ("estrategia", "Estratégia", 130), ("ops", "Ops", 40),
            ("wr", "WR%", 60), ("pnl", "P&L", 75)
        ]:
            self._an_strat_tree.heading(col, text=hdr_txt)
            self._an_strat_tree.column(col, width=w, anchor="center")
        self._an_strat_tree.column("estrategia", anchor="w")
        an_sc3 = ttk.Scrollbar(an_left, orient="vertical",
                                command=self._an_strat_tree.yview)
        self._an_strat_tree.configure(yscroll=an_sc3.set)
        self._an_strat_tree.grid(row=3, column=0, sticky="nsew")
        an_sc3.grid(row=3, column=1, sticky="ns")
        self._an_strat_tree.tag_configure("an_good", background="#143820", foreground="#00e676")
        self._an_strat_tree.tag_configure("an_ok",   background="#1e1e00", foreground="#ffab00")
        self._an_strat_tree.tag_configure("an_bad",  background="#3d1010", foreground="#ff5252")

        # Painel direito: breakdown por hora + donut estilo
        an_right = tk.Frame(f_analytics, bg=c["bg_card"])
        an_right.grid(row=0, column=1, sticky="nsew", padx=(2, 6), pady=6)
        an_right.columnconfigure(0, weight=1)
        an_right.rowconfigure(1, weight=1)
        an_right.rowconfigure(3, weight=1)

        tk.Label(an_right, text="⏰ Performance por Hora",
                 font=("Segoe UI", 9, "bold"), bg=c["bg_card"], fg=c["primary"]
                 ).grid(row=0, column=0, columnspan=2, sticky="w", padx=4, pady=(4, 4))

        hour_cols = ("hora", "ops", "wr", "pnl")
        self._an_hour_tree = ttk.Treeview(an_right, columns=hour_cols,
                                           show="headings", height=5)
        for col, hdr_txt, w in [
            ("hora", "Hora", 60), ("ops", "Ops", 40),
            ("wr", "WR%", 60), ("pnl", "P&L", 80)
        ]:
            self._an_hour_tree.heading(col, text=hdr_txt)
            self._an_hour_tree.column(col, width=w, anchor="center")
        an_sc2 = ttk.Scrollbar(an_right, orient="vertical",
                                command=self._an_hour_tree.yview)
        self._an_hour_tree.configure(yscroll=an_sc2.set)
        self._an_hour_tree.grid(row=1, column=0, sticky="nsew")
        an_sc2.grid(row=1, column=1, sticky="ns")
        self._an_hour_tree.tag_configure("an_good", background="#143820", foreground="#00e676")
        self._an_hour_tree.tag_configure("an_ok",   background="#1e1e00", foreground="#ffab00")
        self._an_hour_tree.tag_configure("an_bad",  background="#3d1010", foreground="#ff5252")

        # Painel de insights rápidos
        tk.Label(an_right, text="💡 Insights da Sessão",
                 font=("Segoe UI", 9, "bold"), bg=c["bg_card"], fg=c["primary"]
                 ).grid(row=2, column=0, columnspan=2, sticky="w", padx=4, pady=(8, 4))

        insights_frame = tk.Frame(an_right, bg=c["bg_lighter"],
                                   highlightbackground=c["border"], highlightthickness=1)
        insights_frame.grid(row=3, column=0, columnspan=2, sticky="nsew", padx=2, pady=2)
        self._an_insights_text = tk.Text(insights_frame, bg=c["bg_lighter"], fg=c["text_main"],
                                          font=("Segoe UI", 9), relief="flat", state="disabled",
                                          wrap="word", height=5)
        self._an_insights_text.pack(fill="both", expand=True, padx=6, pady=6)
        self._an_insights_text.tag_config("good",  foreground="#00e676")
        self._an_insights_text.tag_config("warn",  foreground="#ffab00")
        self._an_insights_text.tag_config("bad",   foreground="#ff5252")
        self._an_insights_text.tag_config("title", foreground=c["primary"], font=("Segoe UI", 9, "bold"))

        # Botão refresh analytics
        ttk.Button(an_right, text="🔄 Atualizar Métricas",
                   command=self._refresh_analytics
                   ).grid(row=4, column=0, columnspan=2, sticky="ew", padx=4, pady=(2,2))
        ttk.Button(an_right, text="🎯 Priorizar top ativos agora",
                   command=self._apply_intel_top_assets
                   ).grid(row=5, column=0, columnspan=2, sticky="ew", padx=4, pady=(0,4))

        # ── Aba: 🤖 Calibração IA ────────────────────────────────────────────
        # Mostra se a probabilidade que a IA (Groq/Gemini/Z.ai) dá pra cada
        # sinal bate com o resultado real — ex.: se a IA diz "80%" e só 50%
        # ganha na prática, ela está mal calibrada (excesso de confiança).
        # Alimentado por self._engine._ai_decision_log (ver _ai_llm_validate_entry
        # e o bloco de liquidação de trade no motor).
        f_calib = tk.Frame(nb, bg=c["bg_card"])
        nb.add(f_calib, text=" 🤖 Calibração IA ")
        f_calib.columnconfigure(0, weight=1)
        f_calib.columnconfigure(1, weight=1)
        f_calib.rowconfigure(1, weight=1)

        # Cabeçalho
        _cal_hdr = tk.Frame(f_calib, bg=c["primary"])
        _cal_hdr.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(6,4), padx=6)
        tk.Label(_cal_hdr, text="🤖  Calibração da IA — Probabilidade Prevista × Resultado Real",
                 font=("Segoe UI", 10, "bold"),
                 bg=c["primary"], fg="white").pack(side="left", padx=10, pady=5)
        ttk.Button(_cal_hdr, text="🔄",
                   command=self._refresh_ai_calibration,
                   width=3).pack(side="right", padx=6, pady=2)

        # ── Painel esquerdo: por faixa de probabilidade (calibração agregada) ──
        cal_left = tk.Frame(f_calib, bg=c["bg_card"])
        cal_left.grid(row=1, column=0, sticky="nsew", padx=(6,2), pady=(0,6))
        cal_left.columnconfigure(0, weight=1)
        cal_left.rowconfigure(1, weight=1)

        tk.Label(cal_left, text="📊  Por faixa de probabilidade (todas as previsões resolvidas)",
                 font=("Segoe UI", 9, "bold"), bg=c["bg_card"], fg=c["primary"]
                 ).grid(row=0, column=0, sticky="w", padx=4, pady=(4,4))

        _ccols = ("faixa", "n", "prob_media", "wr_real", "delta")
        self._calib_tree = ttk.Treeview(cal_left, columns=_ccols,
                                         show="headings", height=8)
        for col, hdr, w in [
            ("faixa",      "Faixa prevista", 120),
            ("n",          "Nº previsões",    90),
            ("prob_media", "Prob. média",     90),
            ("wr_real",    "WR real",         90),
            ("delta",      "Diferença",       90),
        ]:
            self._calib_tree.heading(col, text=hdr)
            self._calib_tree.column(col, width=w, anchor="center")
        self._calib_tree.column("faixa", anchor="w")
        _csc = ttk.Scrollbar(cal_left, orient="vertical",
                              command=self._calib_tree.yview)
        self._calib_tree.configure(yscroll=_csc.set)
        self._calib_tree.grid(row=1, column=0, sticky="nsew")
        _csc.grid(row=1, column=1, sticky="ns")
        self._calib_tree.tag_configure("cgood", background="#143820", foreground="#00e676")
        self._calib_tree.tag_configure("cok",   background="#1e1e00", foreground="#ffab00")
        self._calib_tree.tag_configure("cbad",  background="#3d1010", foreground="#ff5252")
        self._calib_tree.tag_configure("cneutral", background="#181826", foreground="#aaaacc")

        _cal_leg = tk.Frame(cal_left, bg=c["bg_card"])
        _cal_leg.grid(row=2, column=0, columnspan=2, sticky="w", padx=4, pady=(4,0))
        for txt, fg in [("Diferença ≤5pp: bem calibrada", "#00e676"),
                        ("5-15pp: aceitável", "#ffab00"),
                        (">15pp: mal calibrada", "#ff5252")]:
            tk.Label(_cal_leg, text=f"■ {txt}", font=("Segoe UI", 8),
                     bg=c["bg_card"], fg=fg).pack(side="left", padx=6)

        # Card resumo geral
        _cal_sumcard = tk.Frame(cal_left, bg=c["bg_lighter"],
                                 highlightbackground=c["border"], highlightthickness=1)
        _cal_sumcard.grid(row=3, column=0, columnspan=2, sticky="ew", padx=2, pady=(10,2))
        tk.Label(_cal_sumcard, text="📐 Resumo Geral",
                 font=("Segoe UI", 9, "bold"),
                 bg=c["bg_card"], fg=c["text_muted"]).pack(fill="x", padx=8, pady=(6,2))

        def _cal_stat(lbl, init, col=None):
            r = tk.Frame(_cal_sumcard, bg=c["bg_lighter"])
            r.pack(fill="x", padx=8, pady=1)
            tk.Label(r, text=lbl, font=("Segoe UI", 7),
                     bg=c["bg_lighter"], fg=c["text_muted"]).pack(side="left")
            v = tk.Label(r, text=init, font=("Consolas", 8, "bold"),
                         bg=c["bg_lighter"], fg=col or c["text_main"])
            v.pack(side="right")
            return v

        self._cal_n_total   = _cal_stat("Previsões resolvidas:", "0")
        self._cal_mae       = _cal_stat("Erro médio (MAE):",     "—")
        self._cal_bias      = _cal_stat("Viés:",                 "—")
        tk.Frame(_cal_sumcard, bg=c["bg_lighter"], height=4).pack()

        # ── Painel direito: por ativo+estratégia (maiores amostras) ──────────
        cal_right = tk.Frame(f_calib, bg=c["bg_card"])
        cal_right.grid(row=1, column=1, sticky="nsew", padx=(2,6), pady=(0,6))
        cal_right.columnconfigure(0, weight=1)
        cal_right.rowconfigure(1, weight=1)

        tk.Label(cal_right, text="🔍  Por ativo + estratégia (mín. 5 previsões resolvidas)",
                 font=("Segoe UI", 9, "bold"), bg=c["bg_card"], fg=c["primary"]
                 ).grid(row=0, column=0, sticky="w", padx=4, pady=(4,4))

        _pcols = ("par", "n", "prob_media", "wr_real", "delta")
        self._calib_pair_tree = ttk.Treeview(cal_right, columns=_pcols,
                                              show="headings", height=8)
        for col, hdr, w in [
            ("par",        "Ativo :: Estratégia", 220),
            ("n",          "Nº",                    40),
            ("prob_media", "Prob. média",           90),
            ("wr_real",    "WR real",               80),
            ("delta",      "Diferença",              80),
        ]:
            self._calib_pair_tree.heading(col, text=hdr)
            self._calib_pair_tree.column(col, width=w, anchor="center")
        self._calib_pair_tree.column("par", anchor="w")
        _pcsc = ttk.Scrollbar(cal_right, orient="vertical",
                               command=self._calib_pair_tree.yview)
        self._calib_pair_tree.configure(yscroll=_pcsc.set)
        self._calib_pair_tree.grid(row=1, column=0, sticky="nsew")
        _pcsc.grid(row=1, column=1, sticky="ns")
        self._calib_pair_tree.tag_configure("cgood", background="#143820", foreground="#00e676")
        self._calib_pair_tree.tag_configure("cok",   background="#1e1e00", foreground="#ffab00")
        self._calib_pair_tree.tag_configure("cbad",  background="#3d1010", foreground="#ff5252")

        tk.Label(cal_right,
             text="Diferença = |probabilidade média prevista − win rate real|. Valores "
                  "altos indicam que a IA está sistematicamente otimista (prob. média > "
                  "WR real) ou pessimista (prob. média < WR real) nesse par. Amostras "
                  "pequenas (<5) são ruído estatístico — ignore.",
             font=("Segoe UI", 8, "italic"), bg=c["bg_card"], fg=c["text_muted"],
             wraplength=420, justify="left"
             ).grid(row=2, column=0, columnspan=2, sticky="w", padx=4, pady=(6,2))

        ttk.Button(cal_right, text="🔄 Atualizar Calibração",
                   command=self._refresh_ai_calibration
                   ).grid(row=3, column=0, columnspan=2, sticky="ew", padx=4, pady=(6,2))

        self._ai_calib_last = 0

        # Banco de Dados
        f_db = tk.Frame(nb, bg=c["bg_card"])
        nb.add(f_db, text=" 📅 Banco de Dados ")

        # ── Header com totais ──────────────────────────────────────────────────
        db_header = tk.Frame(f_db, bg=c["bg_card"])
        db_header.pack(fill="x", padx=10, pady=(8, 4))
        tk.Label(db_header, text="📅  Banco de Dados Permanente",
                 font=("Segoe UI", 11, "bold"),
                 bg=c["bg_card"], fg=c["primary"]).pack(side="left")

        db_btn_frame = tk.Frame(db_header, bg=c["bg_card"])
        db_btn_frame.pack(side="right")

        def _export_db_csv():
            from tkinter import filedialog as _fd
            path = _fd.asksaveasfilename(
                defaultextension=".csv",
                filetypes=[("CSV", "*.csv")],
                initialfile=f"banco_dados_{datetime.now().strftime('%Y%m%d')}.csv")
            if not path: return
            try:
                lines = ["Data,Operações,Wins,Losses,Lucro,Win Rate%"]
                for dkey in sorted(self.trades_db.keys()):
                    entry = self.trades_db[dkey]
                    w = entry.get("wins",0); l = entry.get("losses",0)
                    t = w + l; p = entry.get("profit",0.0)
                    wr = f"{w/t*100:.1f}" if t > 0 else "0.0"
                    lines.append(f"{dkey},{t},{w},{l},{p:.2f},{wr}")
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                messagebox.showinfo("✅", f"Exportado!\n{path}")
            except Exception as e:
                messagebox.showerror("Erro", str(e))

        def _export_db_txt():
            from tkinter import filedialog as _fd
            path = _fd.asksaveasfilename(
                defaultextension=".txt",
                filetypes=[("Texto", "*.txt")],
                initialfile=f"banco_dados_{datetime.now().strftime('%Y%m%d')}.txt")
            if not path: return
            try:
                lines = ["=" * 55, "  BANCO DE DADOS — ROBÔ IQ OPTION", "=" * 55]
                all_w = all_l = 0; all_p = 0.0
                for dkey in sorted(self.trades_db.keys()):
                    entry = self.trades_db[dkey]
                    w = entry.get("wins",0); l = entry.get("losses",0)
                    t = w + l; p = entry.get("profit",0.0)
                    wr = f"{w/t*100:.1f}%" if t > 0 else "0.0%"
                    sign = "+" if p >= 0 else ""
                    lines.append(f"[{dkey}]  {t} ops  |  {w}W {l}L  |  {sign}${p:.2f}  |  {wr}")
                    all_w += w; all_l += l; all_p += p
                all_t = all_w + all_l
                lines.append("-" * 55)
                all_wr = f"{all_w/all_t*100:.1f}%" if all_t > 0 else "0.0%"
                sign = "+" if all_p >= 0 else ""
                lines.append(f"TOTAL: {all_t} ops | {all_w}W {all_l}L | {sign}${all_p:.2f} | {all_wr}")
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                messagebox.showinfo("✅", f"Exportado!\n{path}")
            except Exception as e:
                messagebox.showerror("Erro", str(e))

        tk.Button(db_btn_frame, text="🔄 Atualizar",
                  command=lambda: [self.trades_db.update(self._load_trades_db()),
                                   self._update_db_preview()],
                  bg=self.colors["bg_lighter"], fg="white", relief="flat", cursor="hand2",
                  font=("Segoe UI", 8, "bold"), padx=6
                  ).pack(side="left", padx=2)
        tk.Button(db_btn_frame, text="📤 CSV", command=_export_db_csv,
                  bg=c["bg_lighter"], fg="white", relief="flat", cursor="hand2",
                  font=("Segoe UI", 8, "bold"), padx=6
                  ).pack(side="left", padx=2)
        tk.Button(db_btn_frame, text="📄 TXT", command=_export_db_txt,
                  bg=c["bg_lighter"], fg="white", relief="flat", cursor="hand2",
                  font=("Segoe UI", 8, "bold"), padx=6
                  ).pack(side="left", padx=2)
        tk.Button(db_btn_frame, text="📊 Histórico Completo",
                  command=self.show_history_window,
                  bg=c["primary"], fg="white", relief="flat", cursor="hand2",
                  font=("Segoe UI", 8, "bold"), padx=6
                  ).pack(side="left", padx=2)

        # ── Cards de resumo total ─────────────────────────────────────────────
        db_cards = tk.Frame(f_db, bg=c["bg_card"])
        db_cards.pack(fill="x", padx=10, pady=4)
        for i in range(5):
            db_cards.columnconfigure(i, weight=1)

        def _db_total_stats():
            """Calcula totais globais do banco de dados."""
            all_w = all_l = 0; all_p = 0.0; days_pos = days_neg = 0
            for entry in self.trades_db.values():
                w = entry.get("wins",0); l = entry.get("losses",0); p = entry.get("profit",0.0)
                all_w += w; all_l += l; all_p += p
                if p >= 0: days_pos += 1
                else:      days_neg += 1
            return all_w, all_l, all_p, days_pos, days_neg

        def _mini_card(col, title, value, color):
            f = tk.Frame(db_cards, bg=c["bg_lighter"],
                         highlightbackground=c["border"], highlightthickness=1)
            f.grid(row=0, column=col, sticky="ew", padx=3, pady=2, ipadx=4, ipady=4)
            tk.Label(f, text=title, font=("Segoe UI", 7), bg=c["bg_lighter"],
                     fg=c["text_muted"]).pack()
            lbl = tk.Label(f, text=value, font=("Consolas", 11, "bold"),
                           bg=c["bg_lighter"], fg=color)
            lbl.pack()
            return lbl

        all_w, all_l, all_p, days_pos, days_neg = _db_total_stats()
        all_t = all_w + all_l
        all_wr = f"{all_w/all_t*100:.1f}%" if all_t > 0 else "0%"
        p_sign = "+" if all_p >= 0 else ""
        p_color = c["success"] if all_p >= 0 else c["danger"]
        self._db_lbl_total    = _mini_card(0, "Total Ops",    str(all_t),     c["text_main"])
        self._db_lbl_wins     = _mini_card(1, "Total Wins",   str(all_w),     c["success"])
        self._db_lbl_losses   = _mini_card(2, "Total Losses", str(all_l),     c["danger"])
        self._db_lbl_wr       = _mini_card(3, "Win Rate",     all_wr,         c["secondary"])
        self._db_lbl_profit   = _mini_card(4, "P&L Total",    f"{p_sign}${all_p:.2f}", p_color)

        # ── Heatmap semanal (últimas 4 semanas) ───────────────────────────────
        heatmap_frame = tk.Frame(f_db, bg=c["bg_card"])
        heatmap_frame.pack(fill="x", padx=10, pady=(6, 2))

        tk.Label(heatmap_frame, text="🔥 Heatmap — Últimas 4 Semanas:",
                 font=("Segoe UI", 9, "bold"), bg=c["bg_card"],
                 fg=c["text_muted"]).pack(anchor="w", pady=(0, 4))

        hm_canvas_frame = tk.Frame(heatmap_frame, bg=c["bg_card"])
        hm_canvas_frame.pack(fill="x")

        dias_nomes = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
        cell_w, cell_h, gap = 36, 28, 4

        # Labels dos dias
        for i, dia in enumerate(dias_nomes):
            tk.Label(hm_canvas_frame, text=dia, font=("Segoe UI", 7),
                     bg=c["bg_card"], fg=c["text_muted"],
                     width=4, anchor="center").grid(row=0, column=i+1, padx=1)

        # Semanas (4 linhas)
        today_d = date.today()
        monday  = today_d - timedelta(days=today_d.weekday())
        self._hm_cells = {}

        for sem in range(3, -1, -1):
            row_num = 3 - sem + 1
            week_start = monday - timedelta(weeks=sem)
            week_lbl = week_start.strftime("%d/%m")
            tk.Label(hm_canvas_frame, text=week_lbl, font=("Segoe UI", 6),
                     bg=c["bg_card"], fg=c["text_muted"],
                     width=4).grid(row=row_num, column=0, padx=(0, 4))

            for dow in range(7):
                d    = week_start + timedelta(days=dow)
                key  = d.strftime("%Y-%m-%d")
                ent  = self.trades_db.get(key, {})
                pnl  = ent.get("profit", 0.0)
                ops  = ent.get("wins", 0) + ent.get("losses", 0)
                if ops == 0:
                    bg_c = c["bg_lighter"]
                    txt  = "—"
                elif pnl > 10:
                    bg_c = "#006400"
                    txt  = f"+{pnl:.0f}"
                elif pnl > 0:
                    bg_c = "#1b5e20"
                    txt  = f"+{pnl:.0f}"
                elif pnl == 0:
                    bg_c = c["border"]
                    txt  = "0"
                elif pnl > -10:
                    bg_c = "#7d1717"
                    txt  = f"{pnl:.0f}"
                else:
                    bg_c = "#4a0000"
                    txt  = f"{pnl:.0f}"
                fg_c = "white" if ops > 0 else c["text_muted"]
                cell = tk.Label(hm_canvas_frame, text=txt,
                                font=("Segoe UI", 7), bg=bg_c, fg=fg_c,
                                width=4, height=1, relief="flat",
                                cursor="hand2" if ops > 0 else "arrow")
                cell.grid(row=row_num, column=dow+1, padx=1, pady=1, sticky="nsew")
                if ops > 0:
                    wr_d = ent.get("wins", 0) / ops * 100
                    tooltip_txt = f"{key}: {ops} ops | WR: {wr_d:.0f}% | P&L: {pnl:+.2f}"
                    cell.bind("<Enter>", lambda e, t=tooltip_txt: self._set_status(t))
                    cell.bind("<Leave>", lambda e: self._set_status(""))
                self._hm_cells[key] = cell

        # ── Tabela diária (últimos 30 dias) ─────────────────────────────────
        tk.Label(f_db, text="📆 Histórico por Dia (últimos 30 dias):",
                 font=("Segoe UI", 9, "bold"),
                 bg=c["bg_card"], fg=c["text_muted"]).pack(anchor="w", padx=10, pady=(6, 2))

        # Frame container com grid (scrollbars requerem grid no mesmo parent)
        db_tree_frame = tk.Frame(f_db, bg=c["bg_card"])
        db_tree_frame.pack(fill="both", expand=True, padx=10, pady=(0, 4))
        db_tree_frame.columnconfigure(0, weight=1)
        db_tree_frame.rowconfigure(0, weight=1)

        # Widgets criados como filhos de db_tree_frame (evita conflito pack/grid)
        db_cols = ("data", "diaSemana", "total", "wins", "losses", "winrate", "profit", "status")
        self.tree_db_preview = ttk.Treeview(db_tree_frame, columns=db_cols, show="headings", height=8)
        for col, hdr, w in [
            ("data",      "Data",      90),
            ("diaSemana", "Dia",       60),
            ("total",     "Ops",       45),
            ("wins",      "✅ W",      45),
            ("losses",    "❌ L",      45),
            ("winrate",   "Win%",      55),
            ("profit",    "Lucro",     85),
            ("status",    "Status",    70),
        ]:
            self.tree_db_preview.heading(col, text=hdr)
            self.tree_db_preview.column(col, width=w, anchor="center")
        db_sc   = ttk.Scrollbar(db_tree_frame, orient="vertical",   command=self.tree_db_preview.yview)
        db_sc_h = ttk.Scrollbar(db_tree_frame, orient="horizontal", command=self.tree_db_preview.xview)
        self.tree_db_preview.configure(yscrollcommand=db_sc.set, xscrollcommand=db_sc_h.set)
        self.tree_db_preview.grid(row=0, column=0, sticky="nsew")

        def _on_db_day_click(event):
            """Duplo clique no dia → abre janela com trades individuais desse dia."""
            sel = self.tree_db_preview.selection()
            if not sel: return
            vals = self.tree_db_preview.item(sel[0], "values")
            if not vals: return
            day_key = vals[0]
            entry = self.trades_db.get(day_key, {})
            trades = entry.get("trades", [])
            if not trades:
                messagebox.showinfo("Sem trades", f"Nenhum trade registrado em {day_key}")
                return
            # Janela popup com trades do dia
            pop = tk.Toplevel(self.root)
            pop.title(f"📋 Trades de {day_key}")
            pop.configure(bg=self.colors["bg_main"])
            pop.geometry("720x420")
            pop.transient(self.root)
            hdr = tk.Label(pop, text=f"📋  {day_key}  —  {len(trades)} operações",
                           font=("Segoe UI", 10, "bold"),
                           bg=self.colors["bg_main"], fg=self.colors["primary"])
            hdr.pack(padx=10, pady=(8,4), anchor="w")
            cols = ("hora", "ativo", "dir", "resultado", "lucro", "estrategia", "info")
            hdrs = ("Hora", "Ativo", "Dir", "Resultado", "Lucro", "Estratégia", "Info")
            widths = (65, 110, 45, 70, 70, 120, 150)
            frame_t = tk.Frame(pop, bg=self.colors["bg_main"])
            frame_t.pack(fill="both", expand=True, padx=8, pady=(0,8))
            tree_p = ttk.Treeview(frame_t, columns=cols, show="headings", height=15)
            for col, hdr_txt, w in zip(cols, hdrs, widths):
                tree_p.heading(col, text=hdr_txt)
                tree_p.column(col, width=w, anchor="center")
            tree_p.tag_configure("win", foreground=self.colors["success"])
            tree_p.tag_configure("loss", foreground=self.colors["danger"])
            sc_p = ttk.Scrollbar(frame_t, orient="vertical", command=tree_p.yview)
            tree_p.configure(yscrollcommand=sc_p.set)
            tree_p.grid(row=0, column=0, sticky="nsew")
            sc_p.grid(row=0, column=1, sticky="ns")
            frame_t.columnconfigure(0, weight=1); frame_t.rowconfigure(0, weight=1)
            for t in trades:
                res = t.get("result", t.get("resultado", "?"))
                lucro = t.get("lucro", t.get("profit_str", "?"))
                tag = "win" if "WIN" in str(res).upper() else "loss"
                tree_p.insert("", tk.END, values=(
                    t.get("hora", "?"), t.get("asset", t.get("ativo", "?")),
                    t.get("dir", "?"), res, lucro,
                    t.get("strategy", t.get("estrategia", "?")),
                    t.get("info", "")
                ), tags=(tag,))
            # Export button
            def _exp():
                from tkinter import filedialog as _fd
                p = _fd.asksaveasfilename(defaultextension=".csv",
                    filetypes=[("CSV","*.csv")], initialfile=f"trades_{day_key}.csv")
                if not p: return
                rows = ["Hora,Ativo,Direcao,Resultado,Lucro,Estrategia,Info"]
                for t in trades:
                    rows.append(",".join(str(t.get(k,"")) for k in
                                        ["hora","asset","dir","result","lucro","strategy","info"]))
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write("\n".join(rows))
                messagebox.showinfo("✅", f"Exportado: {p}")
            tk.Button(pop, text="📤 Exportar CSV do dia", command=_exp,
                      bg=self.colors["primary"], fg="white", relief="flat",
                      font=("Segoe UI", 8, "bold"), padx=8, pady=4
                      ).pack(pady=(0,8))

        self.tree_db_preview.bind("<Double-1>", _on_db_day_click)
        db_sc.grid(row=0,   column=1, sticky="ns")
        db_sc_h.grid(row=1, column=0, sticky="ew")

        self.tree_db_preview.tag_configure("pos",      foreground="#00e676")
        self.tree_db_preview.tag_configure("neg",      foreground="#ff5252")
        self.tree_db_preview.tag_configure("neutral",  foreground="#ffab00")
        self._update_db_preview()

        # ── Aba: 📡 Ao Vivo — acompanhamento em tempo real da entrada atual ──
        self._build_live_tracking_tab(nb, c)
        self._build_gerenciamento_tab(nb, c)

    # ── ABA "📡 AO VIVO" — acompanhamento em tempo real ─────────────────────

    def _build_live_tracking_tab(self, nb, c):
        """Aba com gráfico de velas em tempo real do ativo em operação,
        mostrando onde foi a entrada e se está dando WIN ou LOSS assim que
        o resultado chega. Fica ao lado de Banco de Dados / Top Ativos."""
        f_live_rt = tk.Frame(nb, bg=c["bg_card"])
        nb.add(f_live_rt, text=" 📡 Ao Vivo ")
        f_live_rt.columnconfigure(0, weight=1)
        f_live_rt.columnconfigure(1, weight=0)
        f_live_rt.rowconfigure(0, weight=1)

        # Estado interno do acompanhamento ao vivo
        self._live_state = {
            "chart_asset": None,      # ativo atualmente exibido no gráfico
            "candle_tf": 60,          # timeframe (segundos) usado no request
            "candles": [],            # candles recebidos do engine
            "pending": None,          # operação aberta aguardando resultado
            "last_resolved": None,    # última operação já resolvida (fica visível por um tempo)
            "resolved_at": 0.0,
        }
        self._live_feed_cap = 40

        # ── Gráfico (esquerda) ───────────────────────────────────────────
        f_rt_chart = tk.Frame(f_live_rt, bg=c["bg_card"])
        f_rt_chart.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)

        rt_hdr = tk.Frame(f_rt_chart, bg=c["bg_card"])
        rt_hdr.pack(fill="x", pady=(0, 4))
        self._rt_title_var = tk.StringVar(value="📡 Aguardando a próxima entrada...")
        tk.Label(rt_hdr, textvariable=self._rt_title_var,
                 font=("Segoe UI", 10, "bold"),
                 bg=c["bg_card"], fg=c["primary"]).pack(side="left")
        self._rt_status_badge = tk.Label(
            rt_hdr, text="⏳ SEM OPERAÇÃO", font=("Segoe UI", 9, "bold"),
            bg=c["bg_lighter"], fg=c["text_muted"], padx=8, pady=2)
        self._rt_status_badge.pack(side="right")

        if HAS_MATPLOTLIB:
            self._rt_fig = Figure(facecolor=c["bg_card"])
            self._rt_fig.subplots_adjust(left=0.08, right=0.98, top=0.94, bottom=0.10)
            self._rt_ax = self._rt_fig.add_subplot(111)
            self._rt_ax.set_facecolor(c["bg_lighter"])
            self._rt_ax.grid(color="#3a3a50", linestyle=":", linewidth=0.6, alpha=0.8)
            self._rt_ax.text(0.5, 0.5, "Aguardando a próxima operação...",
                              transform=self._rt_ax.transAxes, ha="center", va="center",
                              color=c["text_muted"], fontsize=11, alpha=0.6)
            self._rt_canvas = FigureCanvasTkAgg(self._rt_fig, master=f_rt_chart)
            self._rt_canvas.get_tk_widget().pack(fill="both", expand=True)
            self._rt_canvas.draw_idle()
        else:
            tk.Label(f_rt_chart, text="⚠ Matplotlib não instalado.\npip install matplotlib",
                     bg=c["bg_card"], fg=c["warning"],
                     font=("Segoe UI", 11), justify="center").pack(expand=True)

        # ── Painel direito: status da operação + feed de entradas ───────
        rt_side = tk.Frame(f_live_rt, bg=c["bg_card"], width=250,
                            highlightbackground=c["border"], highlightthickness=1)
        rt_side.grid(row=0, column=1, sticky="nsew", padx=(0, 4), pady=4)
        rt_side.grid_propagate(False)

        tk.Label(rt_side, text="📡 Operação Atual", font=("Segoe UI", 10, "bold"),
                 bg=c["bg_card"], fg=c["primary"]).pack(anchor="w", padx=10, pady=(10, 6))
        ttk.Separator(rt_side, orient="horizontal").pack(fill="x", padx=8, pady=2)

        def _rt_row(label, initial="—", color=None):
            row = tk.Frame(rt_side, bg=c["bg_card"])
            row.pack(fill="x", padx=10, pady=3)
            tk.Label(row, text=label, font=("Segoe UI", 8),
                     bg=c["bg_card"], fg=c["text_muted"], anchor="w").pack(side="left")
            lbl = tk.Label(row, text=initial, font=("Consolas", 9, "bold"),
                           bg=c["bg_card"], fg=color or c["text_main"], anchor="e")
            lbl.pack(side="right")
            return lbl

        self._rt_asset_lbl   = _rt_row("💱 Ativo:", "—")
        self._rt_dir_lbl     = _rt_row("🎯 Direção:", "—")
        self._rt_amount_lbl  = _rt_row("💵 Valor:", "—")
        self._rt_strat_lbl   = _rt_row("🧠 Estratégia:", "—")
        ttk.Separator(rt_side, orient="horizontal").pack(fill="x", padx=8, pady=4)
        self._rt_entry_lbl   = _rt_row("📍 Entrada:", "—")
        self._rt_price_lbl   = _rt_row("💹 Preço atual:", "—", c["secondary"])
        self._rt_timer_lbl   = _rt_row("⏱️ Expira em:", "—", c["warning"])
        ttk.Separator(rt_side, orient="horizontal").pack(fill="x", padx=8, pady=4)
        self._rt_result_lbl  = _rt_row("🏁 Resultado:", "—")

        tk.Label(rt_side, text="📋 Últimas Entradas", font=("Segoe UI", 9, "bold"),
                 bg=c["bg_card"], fg=c["primary"]).pack(anchor="w", padx=10, pady=(10, 4))

        _rt_cols = ("hora", "ativo", "dir", "res", "lucro")
        self._rt_feed_tree = ttk.Treeview(rt_side, columns=_rt_cols, show="headings", height=12)
        for col, hdr_txt, w in [
            ("hora", "Hora", 55), ("ativo", "Ativo", 70),
            ("dir", "Dir", 35), ("res", "Res.", 45), ("lucro", "Lucro", 55),
        ]:
            self._rt_feed_tree.heading(col, text=hdr_txt)
            self._rt_feed_tree.column(col, width=w, anchor="center")
        self._rt_feed_tree.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self._rt_feed_tree.tag_configure("rt_win",  background="#1a3d1a", foreground="#00e676")
        self._rt_feed_tree.tag_configure("rt_loss", background="#3d1a1a", foreground="#ff5252")
        self._rt_feed_tree.tag_configure("rt_draw", background="#1e1e2e", foreground="#ffab00")

        # Inicia o loop de polling (candles + contador de expiração)
        self._live_poll_tick()

    def _live_request_candles(self, asset):
        """Pede ao engine os candles recentes do ativo em foco na aba Ao Vivo."""
        if not asset:
            return
        self._send_cmd({
            "cmd": "GET_LIVE_CANDLES",
            "asset": asset,
            "timeframe": self._live_state.get("candle_tf", 60) if hasattr(self, "_live_state") else 60,
            "count": 60,
            "req_id": asset,
        })

    def _live_poll_tick(self):
        """Loop autônomo (root.after) — só consulta o backend quando há algo
        relevante para mostrar: operação pendente, ou operação resolvida há
        pouco tempo (janela de 25s para o marcador de resultado 'assentar')."""
        try:
            st = getattr(self, "_live_state", None)
            if st is not None:
                asset = None
                if st.get("pending"):
                    asset = st["pending"]["asset"]
                elif st.get("chart_asset") and (time.time() - st.get("resolved_at", 0)) < 25:
                    asset = st["chart_asset"]
                if asset:
                    self._live_request_candles(asset)
                self._update_live_countdown()
        except Exception:
            pass
        self.root.after(1500, self._live_poll_tick)

    def _update_live_countdown(self):
        st = getattr(self, "_live_state", None)
        if not st or not st.get("pending") or not hasattr(self, "_rt_timer_lbl"):
            return
        try:
            pend = st["pending"]
            remaining = pend["entry_ts"] + pend["expiration_secs"] - time.time()
            if remaining < 0:
                remaining = 0
            mins, secs = divmod(int(remaining), 60)
            self._rt_timer_lbl.config(text=f"{mins:02d}:{secs:02d}")
        except Exception:
            pass

    def _on_live_trade_placed(self, msg: dict):
        """Registra a operação recém-aberta e troca o gráfico da aba Ao Vivo
        para o ativo dela. O marcador de entrada aparece assim que os
        candles chegarem (próximo request)."""
        if not hasattr(self, "_live_state"):
            return
        st = self._live_state
        asset = msg.get("asset")
        try:
            expiration = float(msg.get("expiration_secs", 60.0))
        except Exception:
            expiration = 60.0
        pend = {
            "asset": asset,
            "direction": str(msg.get("direction", "")).upper(),
            "amount": msg.get("amount", 0.0),
            "strategy": msg.get("strategy", "—"),
            "trade_uid": msg.get("trade_uid"),
            "expiration_secs": expiration,
            "entry_ts": float(msg.get("entry_ts", time.time())),
            "entry_price": None,   # preenchido quando os candles chegarem
            "entry_idx": None,
        }
        st["pending"] = pend
        st["last_resolved"] = None
        # FIX AO-VIVO-TIMEFRAME: usa o timeframe REAL da operação (M1/M5/M15...)
        # em vez de M1 fixo, senão o marcador de entrada some do candle errado
        # quando o robô está configurado para M5/M15/etc.
        try:
            chart_tf = int(msg.get("chart_timeframe_secs") or 60)
        except Exception:
            chart_tf = 60
        if chart_tf <= 0:
            chart_tf = 60
        if st.get("chart_asset") != asset or st.get("candle_tf") != chart_tf:
            st["chart_asset"] = asset
            st["candle_tf"] = chart_tf
            st["candles"] = []   # força buscar candles do novo ativo/timeframe

        try:
            _dir_txt = "🟢 CALL ▲" if pend["direction"] == "CALL" else "🔴 PUT ▼"
            self._rt_asset_lbl.config(text=asset)
            self._rt_dir_lbl.config(
                text=_dir_txt,
                fg=self.colors["success"] if pend["direction"] == "CALL" else self.colors["danger"])
            self._rt_amount_lbl.config(text=f"${float(pend['amount']):.2f}")
            self._rt_strat_lbl.config(text=str(pend["strategy"])[:22])
            self._rt_entry_lbl.config(text="aguardando preço...")
            self._rt_price_lbl.config(text="—")
            self._rt_result_lbl.config(text="⏳ Em andamento", fg=self.colors["warning"])
            self._rt_status_badge.config(text="🔴 AO VIVO", bg=self.colors["danger"], fg="white")
            self._rt_title_var.set(f"📡 {asset} — {_dir_txt}")
        except Exception:
            pass

        # Não espera o próximo tick de 1.5s — pede candles imediatamente.
        self._live_request_candles(asset)

    def _on_live_candles(self, msg: dict):
        """Recebe os candles pedidos pela aba Ao Vivo e redesenha o gráfico."""
        st = getattr(self, "_live_state", None)
        if st is None:
            return
        asset = msg.get("asset")
        tf = msg.get("timeframe")
        candles = msg.get("candles") or []
        focus_asset = st["pending"]["asset"] if st.get("pending") else st.get("chart_asset")
        # Ignora respostas atrasadas de um ativo/timeframe que não é mais o foco
        # (evita misturar candles M1 antigos num gráfico que já virou M15, etc.)
        if not candles or asset != focus_asset or (tf is not None and tf != st.get("candle_tf", 60)):
            return
        st["candles"] = candles
        st["chart_asset"] = asset

        # Aproxima o preço de entrada pelo close do candle mais próximo do
        # instante da entrada — a corretora não expõe o preço exato de
        # execução pela API pública, então usamos o candle vigente na hora.
        pend = st.get("pending")
        if pend and pend.get("entry_price") is None:
            try:
                entry_ts = pend["entry_ts"]
                closest = min(candles, key=lambda cd: abs(cd.get("from", 0) - entry_ts))
                pend["entry_price"] = closest.get("close")
                pend["entry_idx"] = candles.index(closest)
                if hasattr(self, "_rt_entry_lbl"):
                    self._rt_entry_lbl.config(text=f"{pend['entry_price']:.5f}")
            except Exception:
                pend["entry_price"] = candles[-1].get("close")
                pend["entry_idx"] = len(candles) - 1

        try:
            if hasattr(self, "_rt_price_lbl"):
                self._rt_price_lbl.config(text=f"{candles[-1].get('close', 0):.5f}")
        except Exception:
            pass

        self._redraw_live_chart()

    def _redraw_live_chart(self):
        """Desenha o gráfico de velas realista da aba Ao Vivo, com o
        marcador de entrada e (quando resolvida) o resultado sobreposto."""
        if not HAS_MATPLOTLIB or not hasattr(self, "_rt_ax"):
            return
        st = self._live_state
        candles = st.get("candles") or []
        if not candles:
            return
        c = self.colors
        ax = self._rt_ax
        ax.clear()
        ax.set_facecolor(c["bg_lighter"])
        ax.grid(color="#3a3a50", linestyle=":", linewidth=0.6, alpha=0.8)

        up_color, down_color = c["success"], c["danger"]
        body_width = 0.6
        all_highs, all_lows = [], []
        for i, cd in enumerate(candles):
            o, cl = cd.get("open", 0.0), cd.get("close", 0.0)
            hi = cd.get("max", max(o, cl))
            lo = cd.get("min", min(o, cl))
            all_highs.append(hi)
            all_lows.append(lo)
            color = up_color if cl >= o else down_color
            ax.plot([i, i], [lo, hi], color=color, linewidth=1.0, solid_capstyle="round")
            body_low, body_high = min(o, cl), max(o, cl)
            height = max(body_high - body_low, (hi - lo) * 0.01 or 1e-6)
            ax.add_patch(Rectangle((i - body_width / 2, body_low), body_width, height,
                                    facecolor=color, edgecolor=color, linewidth=0.5))

        prange = (max(all_highs) - min(all_lows)) if all_highs else 1e-5
        prange = prange or 1e-5

        pend = st.get("pending")
        resolved = st.get("last_resolved")
        active = pend or resolved
        if active and active.get("entry_price") is not None:
            idx = active.get("entry_idx")
            if idx is None or idx >= len(candles):
                idx = len(candles) - 1
            price = active["entry_price"]
            direction = active.get("direction", "CALL")
            marker = "^" if direction == "CALL" else "v"
            mcolor = c["success"] if direction == "CALL" else c["danger"]
            ax.axvline(idx, color=mcolor, linestyle="--", linewidth=1.0, alpha=0.6)
            ax.scatter([idx], [price], marker=marker, s=140, color=mcolor,
                       edgecolors="white", linewidths=1.2, zorder=5)

            label = f"{direction} @ {price:.5f}"
            badge_color = mcolor
            if resolved:
                res = resolved.get("result", "")
                profit = abs(resolved.get("profit", 0.0) or 0.0)
                if res == "WIN":
                    label += f"\n✅ WIN +${profit:.2f}"
                    badge_color = c["success"]
                elif res == "LOSS":
                    label += f"\n❌ LOSS -${profit:.2f}"
                    badge_color = c["danger"]
                else:
                    label += "\n🤝 EMPATE"
                    badge_color = c["warning"]

            offset = prange * 0.06
            text_y = price + offset if direction == "CALL" else price - offset
            va = "bottom" if direction == "CALL" else "top"
            ax.text(idx, text_y, label, ha="center", va=va, fontsize=8,
                    fontweight="bold", color=badge_color)

        ax.set_xlim(-1, len(candles))
        ax.set_ylabel("Preço", color=c["text_muted"], fontsize=8)
        ax.tick_params(colors=c["text_muted"], labelsize=7)
        _tf_secs = st.get("candle_tf", 60)
        _tf_label = f"M{max(1, _tf_secs // 60)}" if _tf_secs >= 60 else f"{_tf_secs}s"
        ax.set_title(f"{st.get('chart_asset', '')} — {_tf_label} (candles reais)",
                     color=c["text_main"], fontsize=9, fontweight="bold", pad=6)
        self._rt_canvas.draw_idle()

    def _on_live_trade_result(self, msg: dict):
        """Resolve a operação pendente na aba Ao Vivo (WIN/LOSS/EMPATE) e
        registra no feed de últimas entradas.

        FIX RACE-CONFIRMACAO-ASSINCRONA: desde que o engine passou a decidir
        o resultado do gale instantaneamente pelo candle (ver
        _try_instant_candle_result no engine) e apurar o valor financeiro
        exato em background (_finalize_order_financials_async), a mensagem
        de trade_result da CONFIRMAÇÃO TARDIA pode chegar DEPOIS que o gale
        seguinte (mesmo ativo, na maioria das vezes) já foi colocado e já
        virou o "pending" atual da aba Ao Vivo. Antes essa mensagem sempre
        chegava ANTES do próximo trade_placed (fluxo síncrono), então casar
        só por "asset" era seguro. Agora não é mais — essa confirmação
        tardia resolveria erroneamente o gale que está em andamento AGORA.
        A tag "async_confirmation" identifica essas mensagens: elas ainda
        atualizam a tabela de histórico (_on_trade_result), só não devem
        mexer no estado "ao vivo" (que já foi resolvido instantaneamente
        quando o gale foi armado).
        """
        if msg.get("async_confirmation"):
            return
        if not hasattr(self, "_live_state"):
            return
        st = self._live_state
        pend = st.get("pending")
        result_raw = str(msg.get("result", "")).upper()
        result = "WIN" if result_raw == "WIN" else ("EMPATE" if "EMP" in result_raw else "LOSS")
        profit = msg.get("profit", 0.0) or 0.0
        asset = msg.get("asset")
        direction = str(msg.get("direction", "")).upper()
        hora = msg.get("hora", datetime.now().strftime("%H:%M:%S"))

        if pend and pend.get("asset") == asset:
            resolved = dict(pend)
        else:
            resolved = {"asset": asset, "direction": direction,
                        "entry_price": None, "entry_idx": None}
        resolved["result"] = result
        resolved["profit"] = profit

        st["pending"] = None
        st["last_resolved"] = resolved
        st["resolved_at"] = time.time()

        try:
            if result == "WIN":
                self._rt_result_lbl.config(text=f"✅ WIN +${abs(profit):.2f}", fg=self.colors["success"])
                self._rt_status_badge.config(text="✅ WIN", bg=self.colors["success"], fg="black")
            elif result == "LOSS":
                self._rt_result_lbl.config(text=f"❌ LOSS -${abs(profit):.2f}", fg=self.colors["danger"])
                self._rt_status_badge.config(text="❌ LOSS", bg=self.colors["danger"], fg="white")
            else:
                self._rt_result_lbl.config(text="🤝 EMPATE", fg=self.colors["warning"])
                self._rt_status_badge.config(text="🤝 EMPATE", bg=self.colors["warning"], fg="black")
            self._rt_timer_lbl.config(text="—")
        except Exception:
            pass

        self._live_feed_add(hora, asset, direction, result, profit)
        self._redraw_live_chart()

    def _live_feed_add(self, hora, asset, direction, result, profit):
        if not hasattr(self, "_rt_feed_tree"):
            return
        try:
            tag = "rt_win" if result == "WIN" else ("rt_loss" if result == "LOSS" else "rt_draw")
            badge = "✅" if result == "WIN" else ("❌" if result == "LOSS" else "🤝")
            lucro_txt = (f"+${abs(profit):.2f}" if result == "WIN"
                         else (f"-${abs(profit):.2f}" if result == "LOSS" else "$0.00"))
            self._rt_feed_tree.insert("", 0, values=(hora, asset, direction[:4], badge, lucro_txt),
                                       tags=(tag,))
            children = self._rt_feed_tree.get_children()
            if len(children) > self._live_feed_cap:
                for extra in children[self._live_feed_cap:]:
                    self._rt_feed_tree.delete(extra)
        except Exception:
            pass

    # ══════════════════════════════════════════════════════════════════════
    # ABA GERENCIAMENTO (Mão Fixa) — nativa em Tkinter, ao lado de "Ao Vivo".
    # Porta a mesma lógica do gerenciador-mao-fixa.html (banca em cadeia,
    # override manual por dia, stats, histórico) direto pro robô, sem
    # depender de navegador externo.
    # ══════════════════════════════════════════════════════════════════════

    # ── Backend (dados) ─────────────────────────────────────────────────────

    def _ledger_default_state(self):
        return {
            "settings": {
                "banca_inicial": 600.0,
                "payout_padrao": 87.0,
                "valor_entrada": 20.0,
                "stake_modo": "fixo",   # "fixo" ou "pct"
                "stop_win": 51.0,
                "stop_loss": 60.0,
            },
            "days": {}   # "YYYY-MM-DD" -> {"trades":[...], "banca_inicio_manual": bool, "banca_inicio": float}
        }

    def _ledger_load(self):
        path = os.path.join(self._base_dir, "ledger_mao_fixa.json")
        self._ledger_file = path
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                base = self._ledger_default_state()
                base["settings"].update(data.get("settings", {}))
                base["days"] = data.get("days", {})
                self._ledger = base
                return
            except Exception:
                pass
        self._ledger = self._ledger_default_state()

    def _ledger_save(self):
        try:
            with open(self._ledger_file, "w", encoding="utf-8") as f:
                json.dump(self._ledger, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    @staticmethod
    def _ledger_round2(v):
        try:
            return round(float(v) + 1e-9, 2)
        except Exception:
            return 0.0

    def _ledger_sorted_day_keys(self):
        return sorted(self._ledger["days"].keys())

    def _ledger_peek_day(self, date_str):
        """Leitura sem efeito colateral — não cria nem persiste o dia."""
        return self._ledger["days"].get(date_str, {"trades": []})

    def _ledger_ensure_day(self, date_str):
        """Cria e persiste o dia de verdade — só a partir de uma ação
        explícita (adicionar operação, editar banca, 'Novo dia')."""
        if date_str not in self._ledger["days"]:
            self._ledger["days"][date_str] = {"trades": []}
        return self._ledger["days"][date_str]

    def _ledger_get_banca_inicio(self, date_str):
        day = self._ledger_peek_day(date_str)
        if day.get("banca_inicio_manual"):
            return self._ledger_round2(day.get("banca_inicio", 0.0))
        keys = [k for k in self._ledger_sorted_day_keys() if k < date_str]
        if keys:
            prev_key = keys[-1]
            return self._ledger_banca_final_do_dia(prev_key)
        return self._ledger_round2(self._ledger["settings"]["banca_inicial"])

    def _ledger_banca_final_do_dia(self, date_str):
        return self._ledger_compute_stats(date_str)["banca_final"]

    def _ledger_set_banca_manual(self, date_str, valor):
        day = self._ledger_ensure_day(date_str)
        day["banca_inicio"] = self._ledger_round2(valor)
        day["banca_inicio_manual"] = True
        self._ledger_save()

    def _ledger_clear_banca_manual(self, date_str):
        if date_str in self._ledger["days"]:
            self._ledger["days"][date_str].pop("banca_inicio_manual", None)
            self._ledger["days"][date_str].pop("banca_inicio", None)
            self._ledger_save()

    def _ledger_compute_stats(self, date_str):
        day = self._ledger_peek_day(date_str)
        banca_inicio = self._ledger_get_banca_inicio(date_str)
        trades = sorted(day.get("trades", []), key=lambda t: (t.get("hora", ""), t.get("id", "")))
        saldo = banca_inicio
        wins = losses = empates = 0
        lucro = 0.0
        max_win = 0.0
        max_loss = 0.0
        rows = []
        for t in trades:
            valor = float(t.get("valor", 0))
            resultado = t.get("resultado", "WIN")
            payout = float(t.get("payout", 0))
            if resultado == "WIN":
                ganho = self._ledger_round2(valor * payout / 100.0)
                wins += 1
                lucro += ganho
                saldo += ganho
                max_win = max(max_win, ganho)
                t_lucro = ganho
            elif resultado == "LOSS":
                losses += 1
                lucro -= valor
                saldo -= valor
                max_loss = max(max_loss, valor)
                t_lucro = -valor
            else:
                empates += 1
                t_lucro = 0.0
            rows.append({**t, "lucro": t_lucro, "saldo_apos": self._ledger_round2(saldo)})
        total = wins + losses
        win_rate = (wins / total * 100.0) if total else 0.0
        return {
            "day": day, "rows": rows, "wins": wins, "losses": losses, "empates": empates,
            "total": total, "win_rate": win_rate, "lucro": self._ledger_round2(lucro),
            "banca_inicio": banca_inicio, "banca_final": self._ledger_round2(banca_inicio + lucro),
            "banca_manual": bool(day.get("banca_inicio_manual")),
            "max_win": max_win, "max_loss": max_loss,
        }

    # ── UI ───────────────────────────────────────────────────────────────

    def _build_gerenciamento_tab(self, nb, c):
        """Aba de gerenciamento de banca (mão fixa) — nativa, ao lado de
        'Ao Vivo'. Porta o gerenciador-mao-fixa.html direto pro robô."""
        import uuid as _uuid
        from datetime import date as _date, timedelta as _timedelta
        from tkinter import simpledialog as _sd

        self._ledger_load()
        self._ledger_current_date = _date.today().isoformat()

        f_ger = tk.Frame(nb, bg=c["bg_card"])
        nb.add(f_ger, text=" 🧮 Gerenciamento ")
        f_ger.columnconfigure(0, weight=1)
        f_ger.columnconfigure(1, weight=1)
        f_ger.columnconfigure(2, weight=1)
        f_ger.rowconfigure(1, weight=1)

        # ── Toolbar (navegação de data + ações) ─────────────────────────
        bar = tk.Frame(f_ger, bg=c["bg_card"])
        bar.grid(row=0, column=0, columnspan=3, sticky="ew", padx=6, pady=(6, 2))

        tk.Button(bar, text="◀", command=lambda: _nav_day(-1),
                  bg=c["bg_lighter"], fg=c["text_main"], relief="flat", width=3).pack(side="left")
        self._ger_date_lbl = tk.Label(bar, text="", font=("Segoe UI", 10, "bold"),
                                       bg=c["bg_card"], fg=c["primary"])
        self._ger_date_lbl.pack(side="left", padx=8)
        tk.Button(bar, text="▶", command=lambda: _nav_day(1),
                  bg=c["bg_lighter"], fg=c["text_main"], relief="flat", width=3).pack(side="left")
        tk.Button(bar, text="Hoje", command=lambda: _goto_today(),
                  bg=c["bg_lighter"], fg=c["text_muted"], relief="flat").pack(side="left", padx=(6, 0))
        tk.Button(bar, text="➕ Novo dia", command=lambda: _novo_dia(),
                  bg=c["bg_lighter"], fg=c["text_muted"], relief="flat").pack(side="left", padx=(6, 0))

        tk.Button(bar, text="⚙️ Configurações", command=lambda: _abrir_config(),
                  bg=c["bg_lighter"], fg=c["text_main"], relief="flat").pack(side="right")
        tk.Button(bar, text="📤 Backup JSON", command=lambda: _export_backup(),
                  bg=c["bg_lighter"], fg=c["text_muted"], relief="flat").pack(side="right", padx=6)
        tk.Button(bar, text="📥 Importar JSON", command=lambda: _import_backup(),
                  bg=c["bg_lighter"], fg=c["text_muted"], relief="flat").pack(side="right")

        # ── Coluna esquerda: Hero + Gauge + Stats ────────────────────────
        left = tk.Frame(f_ger, bg=c["bg_card"])
        left.grid(row=1, column=0, sticky="nsew", padx=6, pady=4)

        hero_card = tk.Frame(left, bg=c["bg_lighter"], highlightbackground=c["border"],
                              highlightthickness=1)
        hero_card.pack(fill="x", pady=(0, 6), ipady=8)

        hero_top = tk.Frame(hero_card, bg=c["bg_lighter"])
        hero_top.pack(fill="x", padx=10)
        tk.Label(hero_top, text="BANCA ATUAL", font=("Segoe UI", 8, "bold"),
                 bg=c["bg_lighter"], fg=c["text_muted"]).pack(side="left")
        tk.Button(hero_top, text="✏️", command=lambda: _editar_banca(),
                  bg=c["bg_lighter"], fg=c["text_muted"], relief="flat", bd=0,
                  font=("Segoe UI", 9)).pack(side="left", padx=4)
        self._ger_reset_banca_btn = tk.Button(
            hero_top, text="↺", command=lambda: _resetar_banca(),
            bg=c["bg_lighter"], fg=c["text_muted"], relief="flat", bd=0, font=("Segoe UI", 9))
        self._ger_manual_tag = tk.Label(hero_top, text="manual", font=("Segoe UI", 7, "bold"),
                                         bg=c["warning"], fg="black", padx=6)

        self._ger_hero_valor = tk.Label(hero_card, text="R$ 0,00", font=("Segoe UI", 24, "bold"),
                                         bg=c["bg_lighter"], fg=c["text_main"])
        self._ger_hero_valor.pack(anchor="w", padx=10)
        self._ger_hero_delta = tk.Label(hero_card, text="", font=("Segoe UI", 9, "bold"),
                                         bg=c["bg_lighter"], fg=c["text_muted"])
        self._ger_hero_delta.pack(anchor="w", padx=10)

        # Gauge de risco (stop loss / stop win)
        gauge_card = tk.Frame(left, bg=c["bg_card"], highlightbackground=c["border"],
                               highlightthickness=1)
        gauge_card.pack(fill="x", pady=(0, 6), ipady=4)
        g_top = tk.Frame(gauge_card, bg=c["bg_card"])
        g_top.pack(fill="x", padx=8, pady=(4, 2))
        tk.Label(g_top, text="📉 SL", font=("Segoe UI", 8), bg=c["bg_card"],
                 fg=c["danger"]).pack(side="left")
        self._ger_sl_lbl = tk.Label(g_top, text="R$0,00 / R$0,00", font=("Segoe UI", 8, "bold"),
                                     bg=c["bg_card"], fg=c["danger"])
        self._ger_sl_lbl.pack(side="left", padx=(4, 10))
        tk.Label(g_top, text="🏆 SW", font=("Segoe UI", 8), bg=c["bg_card"],
                 fg=c["success"]).pack(side="left")
        self._ger_sw_lbl = tk.Label(g_top, text="R$0,00 / R$0,00", font=("Segoe UI", 8, "bold"),
                                     bg=c["bg_card"], fg=c["success"])
        self._ger_sw_lbl.pack(side="left", padx=4)

        self._ger_gauge_canvas = tk.Canvas(gauge_card, height=10, bg=c["bg_lighter"],
                                            highlightthickness=0)
        self._ger_gauge_canvas.pack(fill="x", padx=8, pady=(0, 4))
        self._ger_gauge_canvas.bind("<Configure>", lambda e: _refresh())

        # Stats grid
        stats_card = tk.Frame(left, bg=c["bg_card"], highlightbackground=c["border"],
                               highlightthickness=1)
        stats_card.pack(fill="x", pady=(0, 6))
        self._ger_stat_labels = {}
        stat_defs = [
            ("winrate", "🎯 Taxa acerto"), ("total", "📋 Total ops"),
            ("wins", "✅ Wins"), ("losses", "❌ Losses"),
            ("lucro", "💰 Lucro do dia"), ("banca_ini", "🏦 Banca inicial"),
        ]
        for i, (key, label) in enumerate(stat_defs):
            r, col = divmod(i, 2)
            box = tk.Frame(stats_card, bg=c["bg_lighter"])
            box.grid(row=r, column=col, sticky="nsew", padx=4, pady=4, ipady=4)
            stats_card.columnconfigure(col, weight=1)
            v = tk.Label(box, text="—", font=("Segoe UI", 13, "bold"),
                         bg=c["bg_lighter"], fg=c["text_main"])
            v.pack(pady=(4, 0))
            tk.Label(box, text=label, font=("Segoe UI", 7), bg=c["bg_lighter"],
                     fg=c["text_muted"]).pack(pady=(0, 4))
            self._ger_stat_labels[key] = v

        # ── Coluna do meio: Formulário + Ledger do dia ───────────────────
        mid = tk.Frame(f_ger, bg=c["bg_card"])
        mid.grid(row=1, column=1, sticky="nsew", padx=6, pady=4)
        mid.rowconfigure(1, weight=1)

        form = tk.Frame(mid, bg=c["bg_lighter"], highlightbackground=c["border"],
                         highlightthickness=1)
        form.pack(fill="x", pady=(0, 6), ipady=6)
        tk.Label(form, text="Nova operação", font=("Segoe UI", 9, "bold"),
                 bg=c["bg_lighter"], fg=c["primary"]).grid(
            row=0, column=0, columnspan=4, sticky="w", padx=8, pady=(4, 6))

        def _styled_entry(var, width):
            return tk.Entry(form, textvariable=var, width=width, font=("Segoe UI", 9),
                             bg=c["bg_card"], fg=c["text_main"], insertbackground=c["text_main"],
                             relief="flat", highlightthickness=1,
                             highlightbackground=c["border"], highlightcolor=c["primary"])

        def _field(row, col, label, widget_factory, colspan=1):
            tk.Label(form, text=label, font=("Segoe UI", 8), bg=c["bg_lighter"],
                     fg=c["text_muted"]).grid(row=row, column=col, sticky="w", padx=8)
            w = widget_factory()
            w.grid(row=row + 1, column=col, columnspan=colspan, sticky="ew", padx=8, pady=(0, 6))
            form.columnconfigure(col, weight=1)
            return w

        var_hora = tk.StringVar(value=datetime.now().strftime("%H:%M"))
        var_ativo = tk.StringVar()
        var_direcao = tk.StringVar(value="Compra")
        var_valor = tk.StringVar(value=str(self._ledger["settings"]["valor_entrada"]))
        var_resultado = tk.StringVar(value="WIN")
        var_payout = tk.StringVar(value=str(self._ledger["settings"]["payout_padrao"]))
        var_gale = tk.StringVar(value="0")

        # FIX GRID-COLISÃO: antes, a 1ª leva de campos (Hora/Ativo/Direção/Gale)
        # usava _field(1, ...) — rótulo na linha 1, widget na linha 2 — e a 2ª
        # leva (Valor/Resultado/Payout) usava _field(2, ...) — rótulo TAMBÉM na
        # linha 2, na mesma coluna. Os widgets de Hora/Ativo/Direção ficavam
        # escondidos atrás dos rótulos de Valor/Resultado/Payout (mesma célula
        # do grid). Só "Gale" escapava por estar na coluna 3, sem nada por
        # baixo. Agora a 2ª leva usa linha 3 (rótulo) / linha 4 (widget),
        # sem sobrepor nada.
        _field(1, 0, "Hora", lambda: _styled_entry(var_hora, 8))
        _field(1, 1, "Ativo", lambda: _styled_entry(var_ativo, 12))
        _field(1, 2, "Direção", lambda: ttk.Combobox(
            form, textvariable=var_direcao, values=["Compra", "Venda"], width=8,
            state="readonly", font=("Segoe UI", 9)))
        _field(1, 3, "Gale", lambda: ttk.Combobox(
            form, textvariable=var_gale, values=["0", "1", "2"], width=4,
            state="readonly", font=("Segoe UI", 9)))
        _field(3, 0, "Valor (R$)", lambda: _styled_entry(var_valor, 8))
        _field(3, 1, "Resultado", lambda: ttk.Combobox(
            form, textvariable=var_resultado, values=["WIN", "LOSS", "EMPATE"],
            width=10, state="readonly", font=("Segoe UI", 9)))
        _field(3, 2, "Payout (%)", lambda: _styled_entry(var_payout, 8))

        tk.Button(form, text="➕ Adicionar operação", command=lambda: _add_trade(),
                  bg=c["primary"], fg="white", relief="flat", font=("Segoe UI", 9, "bold")
                  ).grid(row=1, column=4, rowspan=4, sticky="nsew", padx=8, pady=4)
        form.columnconfigure(4, weight=1)

        # Ledger do dia
        led_frame = tk.Frame(mid, bg=c["bg_card"])
        led_frame.pack(fill="both", expand=True)
        cols = ("hora", "ativo", "direcao", "valor", "resultado", "lucro", "saldo")
        heads = {"hora": "Hora", "ativo": "Ativo", "direcao": "Dir.", "valor": "Valor",
                 "resultado": "Result.", "lucro": "Lucro", "saldo": "Saldo"}
        self._ger_tree = ttk.Treeview(led_frame, columns=cols, show="headings", height=14)
        for col in cols:
            self._ger_tree.heading(col, text=heads[col])
            self._ger_tree.column(col, width=70, anchor="center")
        self._ger_tree.tag_configure("win", foreground=c["success"])
        self._ger_tree.tag_configure("loss", foreground=c["danger"])
        self._ger_tree.tag_configure("empate", foreground=c["text_muted"])
        sb = ttk.Scrollbar(led_frame, orient="vertical", command=self._ger_tree.yview)
        self._ger_tree.configure(yscrollcommand=sb.set)
        self._ger_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        tk.Button(mid, text="🗑️ Excluir operação selecionada", command=lambda: _del_trade(),
                  bg=c["bg_lighter"], fg=c["danger"], relief="flat").pack(fill="x", pady=(6, 0))

        # ── Coluna direita: Histórico + mini gráfico ─────────────────────
        right = tk.Frame(f_ger, bg=c["bg_card"])
        right.grid(row=1, column=2, sticky="nsew", padx=6, pady=4)
        right.rowconfigure(1, weight=1)

        tk.Label(right, text="📅 Histórico de dias", font=("Segoe UI", 9, "bold"),
                 bg=c["bg_card"], fg=c["primary"]).pack(anchor="w", pady=(0, 4))

        hist_frame = tk.Frame(right, bg=c["bg_card"])
        hist_frame.pack(fill="both", expand=True)
        hcols = ("data", "ops", "wr", "lucro")
        self._ger_hist_tree = ttk.Treeview(hist_frame, columns=hcols, show="headings", height=12)
        for col, w in zip(hcols, (85, 40, 55, 75)):
            self._ger_hist_tree.heading(col, text=col.upper())
            self._ger_hist_tree.column(col, width=w, anchor="center")
        self._ger_hist_tree.tag_configure("pos", foreground=c["success"])
        self._ger_hist_tree.tag_configure("neg", foreground=c["danger"])
        hsb = ttk.Scrollbar(hist_frame, orient="vertical", command=self._ger_hist_tree.yview)
        self._ger_hist_tree.configure(yscrollcommand=hsb.set)
        self._ger_hist_tree.pack(side="left", fill="both", expand=True)
        hsb.pack(side="right", fill="y")
        self._ger_hist_tree.bind("<<TreeviewSelect>>", lambda e: _click_hist())

        tk.Label(right, text="📈 Evolução da banca", font=("Segoe UI", 9, "bold"),
                 bg=c["bg_card"], fg=c["primary"]).pack(anchor="w", pady=(8, 4))
        self._ger_chart_canvas = tk.Canvas(right, height=120, bg=c["bg_lighter"],
                                            highlightthickness=0)
        self._ger_chart_canvas.pack(fill="x")
        self._ger_chart_canvas.bind("<Configure>", lambda e: _refresh())

        tk.Button(right, text="📄 Exportar CSV do dia", command=lambda: _export_csv(),
                  bg=c["bg_lighter"], fg=c["text_muted"], relief="flat").pack(fill="x", pady=(8, 0))

        # ── Funções internas (fecham sobre as variáveis acima) ───────────

        def _fmt_money(v):
            v = self._ledger_round2(v)
            sign = "-" if v < 0 else ""
            return f"{sign}R$ {abs(v):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")

        def _nav_day(delta):
            d = _date.fromisoformat(self._ledger_current_date) + _timedelta(days=delta)
            self._ledger_current_date = d.isoformat()
            _refresh()

        def _goto_today():
            self._ledger_current_date = _date.today().isoformat()
            _refresh()

        def _novo_dia():
            d = _date.fromisoformat(self._ledger_current_date) + _timedelta(days=1)
            self._ledger_current_date = d.isoformat()
            self._ledger_ensure_day(self._ledger_current_date)
            _refresh()

        def _add_trade():
            try:
                valor = float(str(var_valor.get()).replace(",", "."))
                payout = float(str(var_payout.get()).replace(",", "."))
                gale = int(var_gale.get())
                if valor <= 0:
                    raise ValueError
            except Exception:
                messagebox.showerror("Gerenciamento", "Valor ou payout inválido.")
                return
            if not var_ativo.get().strip():
                messagebox.showerror("Gerenciamento", "Informe o ativo.")
                return
            trade = {
                "id": _uuid.uuid4().hex[:8],
                "hora": var_hora.get().strip() or datetime.now().strftime("%H:%M"),
                "ativo": var_ativo.get().strip().upper(),
                "direcao": var_direcao.get(),
                "valor": valor,
                "resultado": var_resultado.get(),
                "payout": payout,
                "gale": gale,
            }
            day = self._ledger_ensure_day(self._ledger_current_date)
            day["trades"].append(trade)
            self._ledger_save()
            var_ativo.set("")
            var_hora.set(datetime.now().strftime("%H:%M"))
            _refresh()

        def _del_trade():
            sel = self._ger_tree.selection()
            if not sel:
                return
            trade_id = sel[0]
            day = self._ledger_ensure_day(self._ledger_current_date)
            day["trades"] = [t for t in day["trades"] if t["id"] != trade_id]
            self._ledger_save()
            _refresh()

        def _editar_banca():
            atual = self._ledger_get_banca_inicio(self._ledger_current_date)
            val = _sd.askfloat("Editar banca", f"Banca inicial de {self._ledger_current_date}:",
                                initialvalue=atual, minvalue=0.0)
            if val is None:
                return
            self._ledger_set_banca_manual(self._ledger_current_date, val)
            _refresh()

        def _resetar_banca():
            if not messagebox.askyesno(
                    "Gerenciamento",
                    "Voltar a calcular a banca deste dia automaticamente "
                    "(banca final do dia anterior)?"):
                return
            self._ledger_clear_banca_manual(self._ledger_current_date)
            _refresh()

        def _abrir_config():
            win = tk.Toplevel(self.root if hasattr(self, "root") else None)
            win.title("Configurações — Gerenciamento")
            win.configure(bg=c["bg_card"])
            s = self._ledger["settings"]
            fields = [
                ("banca_inicial", "Banca inicial (1º dia)"),
                ("payout_padrao", "Payout padrão (%)"),
                ("valor_entrada", "Valor de entrada padrão (R$)"),
                ("stop_win", "Stop Win (R$)"),
                ("stop_loss", "Stop Loss (R$)"),
            ]
            entries = {}
            for i, (key, label) in enumerate(fields):
                tk.Label(win, text=label, bg=c["bg_card"], fg=c["text_main"],
                         font=("Segoe UI", 9)).grid(row=i, column=0, sticky="w", padx=10, pady=4)
                e = tk.Entry(win, width=12)
                e.insert(0, str(s.get(key, 0)))
                e.grid(row=i, column=1, padx=10, pady=4)
                entries[key] = e

            def _salvar():
                try:
                    for key, e in entries.items():
                        s[key] = float(e.get().replace(",", "."))
                    self._ledger_save()
                    win.destroy()
                    _refresh()
                except Exception:
                    messagebox.showerror("Gerenciamento", "Valor inválido em algum campo.")

            tk.Button(win, text="Salvar", command=_salvar, bg=c["primary"], fg="white",
                      relief="flat").grid(row=len(fields), column=0, columnspan=2, pady=10, sticky="ew",
                                            padx=10)

        def _export_backup():
            from tkinter import filedialog as _fd
            path = _fd.asksaveasfilename(defaultextension=".json",
                                          initialfile="backup_gerenciamento.json",
                                          filetypes=[("JSON", "*.json")])
            if not path:
                return
            try:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(self._ledger, f, ensure_ascii=False, indent=2)
                messagebox.showinfo("Gerenciamento", "Backup exportado com sucesso.")
            except Exception as e:
                messagebox.showerror("Gerenciamento", f"Falha ao exportar: {e}")

        def _import_backup():
            from tkinter import filedialog as _fd
            path = _fd.askopenfilename(filetypes=[("JSON", "*.json")])
            if not path:
                return
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if not messagebox.askyesno(
                        "Gerenciamento",
                        "Importar vai SUBSTITUIR todos os dados atuais do gerenciamento. Continuar?"):
                    return
                base = self._ledger_default_state()
                base["settings"].update(data.get("settings", {}))
                base["days"] = data.get("days", {})
                self._ledger = base
                self._ledger_save()
                _refresh()
            except Exception as e:
                messagebox.showerror("Gerenciamento", f"Falha ao importar: {e}")

        def _export_csv():
            from tkinter import filedialog as _fd
            import csv as _csv
            stats = self._ledger_compute_stats(self._ledger_current_date)
            path = _fd.asksaveasfilename(defaultextension=".csv",
                                          initialfile=f"operacoes_{self._ledger_current_date}.csv",
                                          filetypes=[("CSV", "*.csv")])
            if not path:
                return
            try:
                with open(path, "w", newline="", encoding="utf-8") as f:
                    w = _csv.writer(f)
                    w.writerow(["Hora", "Ativo", "Direção", "Valor", "Resultado", "Payout",
                                "Gale", "Lucro", "Saldo após"])
                    for r in stats["rows"]:
                        w.writerow([r["hora"], r["ativo"], r["direcao"], r["valor"],
                                    r["resultado"], r["payout"], r.get("gale", 0),
                                    r["lucro"], r["saldo_apos"]])
                messagebox.showinfo("Gerenciamento", "CSV exportado com sucesso.")
            except Exception as e:
                messagebox.showerror("Gerenciamento", f"Falha ao exportar: {e}")

        def _click_hist():
            sel = self._ger_hist_tree.selection()
            if not sel:
                return
            self._ledger_current_date = sel[0]
            _refresh()

        def _draw_gauge(stats):
            canv = self._ger_gauge_canvas
            canv.delete("all")
            w = canv.winfo_width() or 300
            h = 10
            sl = self._ledger["settings"]["stop_loss"]
            sw = self._ledger["settings"]["stop_win"]
            lucro = stats["lucro"]
            mid = w / 2.0
            canv.create_rectangle(0, 0, w, h, fill=c["bg_lighter"], width=0)
            if lucro >= 0:
                frac = min(1.0, lucro / sw) if sw else 0
                canv.create_rectangle(mid, 0, mid + frac * mid, h, fill=c["success"], width=0)
            else:
                frac = min(1.0, abs(lucro) / sl) if sl else 0
                canv.create_rectangle(mid - frac * mid, 0, mid, h, fill=c["danger"], width=0)
            canv.create_line(mid, 0, mid, h, fill=c["border"])
            self._ger_sl_lbl.config(text=f"R${max(0,-lucro):.2f} / R${sl:.2f}")
            self._ger_sw_lbl.config(text=f"R${max(0,lucro):.2f} / R${sw:.2f}")

        def _draw_chart():
            canv = self._ger_chart_canvas
            canv.delete("all")
            keys = self._ledger_sorted_day_keys()[-20:]
            if len(keys) < 2:
                return
            vals = [self._ledger_compute_stats(k)["banca_final"] for k in keys]
            w = canv.winfo_width() or 300
            h = canv.winfo_height() or 120
            lo, hi = min(vals), max(vals)
            span = (hi - lo) or 1.0
            pts = []
            n = len(vals)
            for i, v in enumerate(vals):
                x = (i / (n - 1)) * (w - 10) + 5
                y = h - 5 - ((v - lo) / span) * (h - 10)
                pts.extend([x, y])
            color = c["success"] if vals[-1] >= vals[0] else c["danger"]
            canv.create_line(*pts, fill=color, width=2, smooth=True)

        def _refresh():
            stats = self._ledger_compute_stats(self._ledger_current_date)
            self._ger_date_lbl.config(text=self._ledger_current_date)
            self._ger_hero_valor.config(text=_fmt_money(stats["banca_final"]))
            delta = stats["lucro"]
            delta_pct = (delta / stats["banca_inicio"] * 100.0) if stats["banca_inicio"] else 0.0
            sign = "+" if delta >= 0 else ""
            self._ger_hero_delta.config(
                text=f"{sign}{_fmt_money(delta)} ({sign}{delta_pct:.2f}%) hoje",
                fg=c["success"] if delta >= 0 else c["danger"])

            if stats["banca_manual"]:
                self._ger_manual_tag.pack(side="left", padx=4)
                self._ger_reset_banca_btn.pack(side="left")
            else:
                self._ger_manual_tag.pack_forget()
                self._ger_reset_banca_btn.pack_forget()

            self._ger_stat_labels["winrate"].config(text=f"{stats['win_rate']:.1f}%")
            self._ger_stat_labels["total"].config(text=str(stats["total"]))
            self._ger_stat_labels["wins"].config(text=str(stats["wins"]), fg=c["success"])
            self._ger_stat_labels["losses"].config(text=str(stats["losses"]), fg=c["danger"])
            self._ger_stat_labels["lucro"].config(
                text=_fmt_money(stats["lucro"]), fg=c["success"] if stats["lucro"] >= 0 else c["danger"])
            self._ger_stat_labels["banca_ini"].config(text=_fmt_money(stats["banca_inicio"]))

            for row in self._ger_tree.get_children():
                self._ger_tree.delete(row)
            for r in stats["rows"]:
                tag = "win" if r["resultado"] == "WIN" else (
                    "loss" if r["resultado"] == "LOSS" else "empate")
                self._ger_tree.insert(
                    "", "end", iid=r["id"],
                    values=(r["hora"], r["ativo"], r["direcao"], f"R${r['valor']:.2f}",
                            r["resultado"], _fmt_money(r["lucro"]), _fmt_money(r["saldo_apos"])),
                    tags=(tag,))

            for row in self._ger_hist_tree.get_children():
                self._ger_hist_tree.delete(row)
            for k in reversed(self._ledger_sorted_day_keys()):
                st = self._ledger_compute_stats(k)
                tag = "pos" if st["lucro"] >= 0 else "neg"
                self._ger_hist_tree.insert(
                    "", "end", iid=k,
                    values=(k, st["total"], f"{st['win_rate']:.0f}%", _fmt_money(st["lucro"])),
                    tags=(tag,))

            _draw_gauge(stats)
            _draw_chart()

        self._ledger_refresh_gerenciamento_tab = _refresh
        _refresh()

    # ── BARRA DE STATUS ───────────────────────────────────────────────────────

    def _build_status_bar(self):
        c = self.colors
        bar = tk.Frame(self.root, bg=c["bg_card"], pady=3,
                       highlightbackground=c["border"], highlightthickness=1)
        bar.grid(row=2, column=0, sticky="ew")

        def _seg(text, color=None, bold=False, side="left", padx=10):
            lbl = tk.Label(bar, text=text,
                           bg=c["bg_card"], fg=color or c["text_muted"],
                           font=("Segoe UI", 8, "bold" if bold else "normal"), anchor="w")
            lbl.pack(side=side, padx=padx)
            return lbl

        def _divider():
            tk.Label(bar, text="│", bg=c["bg_card"], fg=c["border"],
                     font=("Segoe UI", 10)).pack(side="left", padx=2)

        # Status principal
        self.lbl_status = _seg("Aguardando conexão...", c["text_muted"])
        _divider()

        # Modo
        self._sb_mode    = _seg("DEMO", c["warning"], bold=True, padx=6)
        _divider()

        # Gerenciamento ativo
        self._sb_mgmt    = _seg("Gestão: —", padx=6)
        _divider()

        # Timeframe
        self._sb_tf      = _seg("TF: —", padx=6)
        _divider()

        # Ativos disponíveis
        self.lbl_assets_info = _seg("Ativos: —", side="right", padx=10)

        # Ops sessão (right-aligned)
        self._sb_ops     = _seg("Ops: 0", side="right", padx=6)
        _divider_r = tk.Label(bar, text="│", bg=c["bg_card"], fg=c["border"],
                               font=("Segoe UI", 10))
        _divider_r.pack(side="right", padx=2)

        # Lucro rápido (right)
        self._sb_profit  = _seg("P&L: $0.00", side="right", padx=6)

        # Timer rápido do status bar (atualiza modo/tf/mgmt a cada 2s)
        self._tick_status_bar()

    def _tick_status_bar(self):
        """Atualiza os segmentos dinâmicos da status bar."""
        try:
            c = self.colors
            # Modo conta
            acc = self.combo_account.get() if hasattr(self, "combo_account") else "PRACTICE"
            if acc == "REAL":
                self._sb_mode.config(text="REAL", fg=c["danger"])
            else:
                self._sb_mode.config(text="DEMO", fg=c["warning"])
            # Gerenciamento
            mgmt = self.combo_management.get() if hasattr(self, "combo_management") else "—"
            self._sb_mgmt.config(text=f"Gestão: {mgmt}")
            # Timeframe
            tf = self.combo_timeframe.get() if hasattr(self, "combo_timeframe") else "—"
            self._sb_tf.config(text=f"TF: {tf}")
            # Ops e P&L
            total = self.win_count + self.loss_count
            self._sb_ops.config(text=f"Ops: {total}")
            pnl = self.profit_session
            pnl_col = c["success"] if pnl >= 0 else c["danger"]
            pnl_txt = f"+${pnl:.2f}" if pnl >= 0 else f"-${abs(pnl):.2f}"
            self._sb_profit.config(text=f"P&L: {pnl_txt}", fg=pnl_col)
        except Exception:
            pass
        self.root.after(3000, self._tick_status_bar)  # PERF: 3s (era 2s)

    # =========================================================================
    # AÇÕES DOS BOTÕES
    # =========================================================================

    def _email_label_for(self, broker: str) -> str:
        """Retorna o label do campo de email conforme a corretora selecionada."""
        labels = {
            "IQ Option": "Email IQ Option:",
            "Avalon":    "Email Avalon:",
        }
        return labels.get(broker, f"Email {broker}:")

    def _test_ntfy(self):
        """Envia uma notificação de teste via ntfy.sh sem precisar do engine."""
        topic = self.entry_ntfy_topic.get().strip()
        if not topic:
            messagebox.showwarning("Ntfy", "Digite o nome do tópico antes de testar.")
            return

        def _do():
            try:
                import urllib.request as _ur
                req = _ur.Request(
                    f"https://ntfy.sh/{topic}",
                    data="MonarkaBot conectado! Notificacoes ativas".encode("utf-8"),
                    headers={
                        "Title":    "Teste MonarkaBot",
                        "Priority": "default",
                        "Tags":     "white_check_mark",
                        "Content-Type": "text/plain; charset=utf-8",
                    },
                    method="POST",
                )
                with _ur.urlopen(req, timeout=8) as resp:
                    ok = resp.status == 200
            except Exception as e:
                ok = False
                err_msg = str(e)
                self.root.after(0, lambda: messagebox.showerror(
                    "Ntfy — Erro", f"Falha ao enviar:\n{err_msg}"))
                return
            if ok:
                self.root.after(0, lambda: messagebox.showinfo(
                    "Ntfy — Sucesso ✅",
                    f"Notificação enviada para '{topic}'!\n\nVerifique o app ntfy no celular."))
            else:
                self.root.after(0, lambda: messagebox.showerror(
                    "Ntfy — Erro", "Servidor retornou erro. Verifique o tópico."))

        threading.Thread(target=_do, daemon=True).start()

    def start_login(self):
        if not _HAS_IQ:
            messagebox.showerror("Erro Crítico",
                "A biblioteca 'iqoptionapi' não está instalada.\n"
                "Execute: pip install git+https://github.com/lu-yi/iqoptionapi.git")
            return
        config = self._collect_full_config()
        self.save_config()   # FIX: salva senha/config antes de conectar
        self._btn_state(self.btn_connect, "disabled")
        self._set_status("Conectando...")
        self._show_loading_screen()
        if not self._send_cmd({"cmd": "CONNECT", "config": config}):
            self._close_loading_screen()
            self._btn_state(self.btn_connect, "normal")
            self._set_status("Backend indisponível")

    def _show_loading_screen(self, title="Conectando...", icon="🔌",
                             msg="Conectando à IQ Option..."):
        """Exibe popup de loading animado. Fica aberto até _close_loading_screen()."""
        self._close_loading_screen()   # fecha eventual popup anterior
        c = self.colors
        self._loading_win = tk.Toplevel(self.root)
        win = self._loading_win
        win.title(title)
        win.geometry("340x210")
        win.resizable(False, False)
        win.configure(bg=c["bg_card"])
        win.transient(self.root)
        win.grab_set()
        self.root.update_idletasks()
        rx = self.root.winfo_x() + self.root.winfo_width()  // 2 - 170
        ry = self.root.winfo_y() + self.root.winfo_height() // 2 - 105
        win.geometry(f"340x210+{rx}+{ry}")

        tk.Label(win, text=icon, font=("Segoe UI", 32),
                 bg=c["bg_card"], fg=c["primary"]).pack(pady=(14, 2))
        self._loading_main_lbl = tk.Label(win, text=msg,
                 font=("Segoe UI", 11, "bold"),
                 bg=c["bg_card"], fg=c["text_main"])
        self._loading_main_lbl.pack()
        self._loading_dots_lbl = tk.Label(win, text="",
                 font=("Consolas", 15),
                 bg=c["bg_card"], fg=c["primary"])
        self._loading_dots_lbl.pack(pady=4)
        self._loading_sub_lbl = tk.Label(win, text="",
                 font=("Segoe UI", 8), wraplength=300,
                 bg=c["bg_card"], fg=c["text_muted"])
        self._loading_sub_lbl.pack(pady=(0, 8))

        self._loading_dots_count = 0
        self._animate_loading_dots()

    def _update_loading_text(self, msg: str, sub: str = ""):
        """Atualiza textos do loading sem fechá-lo (ex: conectado → puxando ativos)."""
        try:
            if getattr(self, '_loading_win', None) and self._loading_win.winfo_exists():
                if hasattr(self, '_loading_main_lbl'):
                    self._loading_main_lbl.config(text=msg)
                if hasattr(self, '_loading_sub_lbl'):
                    self._loading_sub_lbl.config(text=sub)
        except Exception:
            pass

    def _animate_loading_dots(self):
        """Anima os pontinhos na tela de loading."""
        if not getattr(self, '_loading_win', None):
            return
        try:
            if not self._loading_win.winfo_exists():
                return
        except Exception:
            return
        dots = "●" * (self._loading_dots_count % 4)
        self._loading_dots_lbl.config(text=dots)
        self._loading_dots_count += 1
        self.root.after(400, self._animate_loading_dots)

    def _close_loading_screen(self):
        """Fecha a tela de loading."""
        try:
            if getattr(self, '_loading_win', None) and self._loading_win.winfo_exists():
                self._loading_win.grab_release()
                self._loading_win.destroy()
                self._loading_win = None
        except Exception:
            pass

    def start_bot(self):
        if not self.is_connected:
            messagebox.showwarning("Atenção", "Conecte-se primeiro!")
            return
        config = self._collect_full_config()
        # Envia config completa ao engine
        if self._engine is not None:
            # Apenas no fallback em thread. No modo normal (processo separado),
            # o config segue pelo comando START abaixo.
            self._engine.running_config = config
        self._session_config = dict(config)   # snapshot para relatório final
        self.save_config()
        self._btn_state(self.btn_start, "disabled")
        self._btn_state(self.btn_pause, "normal")
        self._btn_state(self.btn_stop,  "disabled")  # habilitado pelo "started"
        self.profit_session  = 0.0
        self.win_count       = 0
        self.loss_count      = 0
        self.max_gale_val    = 0
        self.balance_history = [("Inicio", 0.0)]
        self.session_trades  = []
        self._analytics_cache      = {}  # PERF: invalida cache ao reiniciar sessão
        self._analytics_cache_size = -1
        self._analytics_last_ms    = 0
        self._hist_row_count       = 0   # PERF: reset contador de linhas do treeview
        self._table_row_count      = 0
        self._streak_history = []
        self._live_entries   = []   # Fix #6: reset entradas ao vivo
        self.initial_balance_session = self.current_balance  # para cálculo de ROI
        self._draw_streak()
        try:
            self.lbl_live_asset.config(text="Aguardando operação...")
            self.lbl_live_dir.config(text="")
            self.lbl_live_result.config(text="")
            self._redraw_live_entries()
        except Exception:
            pass
        for item in self.tree.get_children():
            self.tree.delete(item)
        # Envia config atualizado junto com START para que mudanças feitas
        # na UI após CONNECT (ex.: whitelist, filtros) cheguem ao engine.
        try:
            _start_cfg = self._collect_full_config()
        except Exception:
            _start_cfg = None
        if _start_cfg:
            sent = self._send_cmd({"cmd": "START", "config": _start_cfg})
        else:
            sent = self._send_cmd({"cmd": "START"})
        if not sent:
            self._btn_state(self.btn_start, "normal")
            self._btn_state(self.btn_pause, "disabled")
            self._btn_state(self.btn_stop, "disabled")
            self.toggle_inputs("normal")
            self._set_status("Backend indisponível")

    def stop_bot(self):
        if not self._send_cmd({"cmd": "STOP"}):
            self._set_status("Backend indisponível")
        self._btn_state(self.btn_pause, "disabled")

    # =========================================================================
    # BUSTERS AUTO-CICLO
    # =========================================================================

    def _busters_cycle_countdown(self, secs_left: int):
        """Exibe countdown de N segundos e reinicia a sessão ao chegar em 0.

        Roda inteiramente na thread da UI via root.after() — sem threads extras.
        Se o robô for parado manualmente durante o countdown, o ciclo é cancelado.
        """
        if not self.is_running:
            # Robô parado manualmente — cancela ciclo
            self._busters_cycle_active = False
            try:
                self.lbl_busters_cycle_countdown.config(text="")
            except Exception:
                pass
            return

        if secs_left > 0:
            try:
                self.lbl_busters_cycle_countdown.config(
                    text=f"🔄 Novo ciclo em {secs_left}s... (PARAR cancela)")
            except Exception:
                pass
            self.root.after(1000, lambda: self._busters_cycle_countdown(secs_left - 1))
        else:
            # Chegou em 0 — reinicia a sessão
            self._busters_restart_cycle()

    def _busters_restart_cycle(self):
        """Reinicia a sessão zerada sem parar o robô — inicia novo ciclo BUSTERS."""
        self._busters_cycle_active = False

        try:
            self.lbl_busters_cycle_countdown.config(text="🔄 Iniciando novo ciclo...")
        except Exception:
            pass

        if not self.is_running:
            return

        # ── Zera stats da UI (igual ao start_bot) ────────────────────────────
        self.profit_session  = 0.0
        self.win_count       = 0
        self.loss_count      = 0
        self.max_gale_val    = 0
        self.balance_history = [("Inicio", 0.0)]
        self.session_trades  = []
        self._analytics_cache      = {}  # PERF: invalida cache ao reiniciar sessão
        self._analytics_cache_size = -1
        self._analytics_last_ms    = 0
        self._hist_row_count       = 0   # PERF: reset contador de linhas do treeview
        self._table_row_count      = 0
        self._streak_history = []
        self._live_entries   = []
        self.initial_balance_session = self.current_balance
        self._draw_streak()

        try:
            self.lbl_live_asset.config(text="Aguardando operação...")
            self.lbl_live_dir.config(text="")
            self.lbl_live_result.config(text="")
            self._redraw_live_entries()
        except Exception:
            pass

        for item in self.tree.get_children():
            self.tree.delete(item)

        # ── Envia CYCLE_RESTART ao engine — zera stats sem parar o loop ──────
        self._send_cmd({"cmd": "CYCLE_RESTART"})

        self._append_log(
            f"🔄 BUSTERS Ciclo #{self._busters_cycle_count} iniciado! "
            f"Stats zeradas. Loop continua sem interrupção.", "SUCCESS")

        try:
            self.lbl_busters_cycle_countdown.config(text="")
            self.lbl_busters_status.config(text="🛡️ Novo ciclo — aguardando entrada...")
        except Exception:
            pass

        self._do_dashboard_update()



    def toggle_pause(self):
        if self.is_paused:
            self.is_paused = False
            self.btn_pause.config(text="⏸  Pausar")
            self._send_cmd({"cmd": "RESUME"})
        else:
            self.is_paused = True
            self.btn_pause.config(text="▶  Retomar")
            self._send_cmd({"cmd": "PAUSE"})

    def toggle_privacy(self):
        self.privacy_mode = not self.privacy_mode
        self._do_dashboard_update()

    # =========================================================================
    # HYDRA AUTO-CICLO
    # =========================================================================

    def _hydra_cycle_countdown(self, secs_left: int):
        """Exibe countdown de N segundos e reinicia a sessão ao chegar em 0.

        Roda inteiramente na thread da UI via root.after() — sem threads extras.
        Se o robô for parado manualmente durante o countdown, o ciclo é cancelado.
        """
        if not self.is_running:
            self._hydra_cycle_active = False
            try:
                self.lbl_hydra_cycle_countdown.config(text="")
            except Exception:
                pass
            return

        if secs_left > 0:
            try:
                self.lbl_hydra_cycle_countdown.config(
                    text=f"🔄 Novo ciclo em {secs_left}s... (PARAR cancela)")
            except Exception:
                pass
            self.root.after(1000, lambda: self._hydra_cycle_countdown(secs_left - 1))
        else:
            self._hydra_restart_cycle()

    def _hydra_restart_cycle(self):
        """Reinicia a sessão zerada sem parar o robô — inicia novo ciclo HYDRA."""
        self._hydra_cycle_active = False

        try:
            self.lbl_hydra_cycle_countdown.config(text="🔄 Iniciando novo ciclo...")
        except Exception:
            pass

        if not self.is_running:
            return

        # ── Zera stats da UI ──────────────────────────────────────────────────
        self.profit_session  = 0.0
        self.win_count       = 0
        self.loss_count      = 0
        self.max_gale_val    = 0
        self.balance_history = [("Inicio", 0.0)]
        self.session_trades  = []
        self._analytics_cache      = {}  # PERF: invalida cache ao reiniciar sessão
        self._analytics_cache_size = -1
        self._analytics_last_ms    = 0
        self._hist_row_count       = 0   # PERF: reset contador de linhas do treeview
        self._table_row_count      = 0
        self._streak_history = []
        self._live_entries   = []
        self.initial_balance_session = self.current_balance
        self._draw_streak()

        try:
            self.lbl_live_asset.config(text="Aguardando operação...")
            self.lbl_live_dir.config(text="")
            self.lbl_live_result.config(text="")
            self._redraw_live_entries()
        except Exception:
            pass

        for item in self.tree.get_children():
            self.tree.delete(item)

        # ── Envia HYDRA_CYCLE_RESTART ao engine ───────────────────────────────
        self._send_cmd({"cmd": "HYDRA_CYCLE_RESTART"})

        self._append_log(
            f"🔄 HYDRA Ciclo #{self._hydra_cycle_count} iniciado! "
            f"Stats zeradas. Loop continua sem interrupção.", "SUCCESS")

        try:
            self.lbl_hydra_cycle_countdown.config(text="")
        except Exception:
            pass

        self._do_dashboard_update()

    # =========================================================================
    # DASHBOARD
    # =========================================================================

    def _schedule_dashboard_update(self, force: bool = False):
        """FIX UI-SPEED: sinaliza render_pass_timer para atualizar dashboard.
        Em vez de after(20) imediato (que bloqueia transicoes), marca uma flag
        que o render_pass_timer (250ms) processa no proximo frame disponivel."""
        if getattr(self, "_window_minimized", False) and not force:
            return
        now = time.monotonic()
        min_interval = 2.0 if self.is_running else 0.5
        if not force and now - getattr(self, "_last_dash_update", 0) < min_interval:
            # Throttle: marca pendente para o render_pass_timer processar
            self._render_dash_pending = True
            return
        self._last_dash_update = now
        self._render_dash_pending = True  # render_pass_timer vai executar

    def _deferred_dashboard_update(self):
        """Executa o update diferido que foi throttled anteriormente."""
        self._dash_update_pending = False
        self._last_dash_update = time.monotonic()
        try:
            self._do_dashboard_update()
        except Exception:
            pass

    def _do_dashboard_update(self):
        try:
            c = self.colors
            bal  = "$ ****" if self.privacy_mode else f"${self.current_balance:.2f}"
            prof = "$ ****" if self.privacy_mode else f"${self.profit_session:.2f}"
            self.lbl_balance.config(text=bal)
            pcolor = c["success"] if self.profit_session >= 0 else c["danger"]
            self.lbl_profit.config(text=prof, fg=pcolor)
            total = self.win_count + self.loss_count
            assertivity = (self.win_count / total * 100) if total > 0 else 0.0
            self.lbl_score.config(text=f"{self.win_count}  ×  {self.loss_count}")
            self.lbl_assertivity.config(text=f"{assertivity:.1f}%")
            # FIX BUG12: só usa lbl_max_gale como "Gale Máx" quando NÃO está em
            # OVERDRIVE SHADOW ou quando a fase é idle — caso contrário _apply_stats
            # já pintou a fase (OD/SOROS/G1...) e não deve ser sobrescrita aqui.
            _is_os_mode = (hasattr(self, 'combo_management') and
                           self.combo_management.get() == "OVERDRIVE SHADOW")
            _os_ph_now  = getattr(self, '_current_os_phase', 'idle')
            if not _is_os_mode or _os_ph_now == 'idle':
                self.lbl_max_gale.config(text=str(self.max_gale_val))
            if hasattr(self, "lbl_assets_info"):
                self.lbl_assets_info.config(text=f"Ativos: {len(self.available_assets)}")
            # Novos cards
            if hasattr(self, "lbl_ops_total"):
                self.lbl_ops_total.config(text=str(total))
            if hasattr(self, "lbl_roi_pct"):
                roi = 0.0
                if self.initial_balance_session > 0:
                    roi = (self.profit_session / self.initial_balance_session) * 100
                roi_color = c["success"] if roi >= 0 else c["danger"]
                self.lbl_roi_pct.config(text=f"{roi:+.2f}%", fg=roi_color)
            if hasattr(self, "lbl_streak_now"):
                if self._streak_history:
                    cur, sym = 0, self._streak_history[-1]
                    for r in reversed(self._streak_history):
                        if r == sym: cur += 1
                        else: break
                    streak_txt = f"{'🟢' if sym=='W' else '🔴'} {cur}×"
                    streak_col = c["success"] if sym == "W" else c["danger"]
                else:
                    streak_txt, streak_col = "—", c["text_muted"]
                self.lbl_streak_now.config(text=streak_txt, fg=streak_col)
            # Atualiza barra de risco
            self._update_risk_bar()
        except Exception:
            pass

    def _tick_timer(self):
        # BUG-UI-6 FIX: não atualiza label quando minimizado (economiza 1 config/s inútil)
        if not getattr(self, "_window_minimized", False):
            if self.is_running and self.start_time:
                delta = datetime.now() - self.start_time
                self.lbl_timer.config(text=str(delta).split('.')[0])
        self.root.after(1000, self._tick_timer)

    def _graph_timer(self):
        """Timer do gráfico — chama update_graph que tem throttle interno de 15s.
        PERF-09: só dispara se a aba Gráfico está visível (update_graph também verifica)."""
        try:
            if self._active_tab_index() == 3:
                self.update_graph()
        except Exception:
            pass
        # PERF: 25s (era 20s) — update_graph tem throttle próprio de 15s
        self.root.after(25000, self._graph_timer)

    def _refresh_graph_stats(self):
        """Atualiza o painel lateral de estatísticas da sessão.
        PERFORMANCE FIX: 1 passagem única em vez de 3 loops separados.
        PERF-14: cache por tamanho da lista — evita re-iterar todos os trades
        a cada redesenho do gráfico (era chamado a cada update_graph())."""
        # FREEZE FIX: não atualiza quando minimizado
        if getattr(self, "_window_minimized", False):
            return
        trades = self.session_trades
        total  = len(trades)
        if total == 0:
            return
        # Cache hit: só reprocessa se session_trades cresceu
        _gs_last = getattr(self, "_gs_last_size", -1)
        if total == _gs_last:
            return
        self._gs_last_size = total
        try:
            wins = losses = 0
            best = float('-inf')
            worst = float('inf')
            total_pf = self.profit_session

            # Peak/loss/drawdown e streaks — 1 passagem
            cum = 0.0
            peak_profit = peak_loss = 0.0
            peak_for_dd = 0.0
            dd = 0.0
            max_w = max_l = cur_w = cur_l = 0
            last_op = "—"

            for t in trades:
                result = t.get("result", "?")
                raw = t.get("lucro", "")
                try:
                    pnl = float(str(raw).replace("+","").replace("$","").replace("R","").strip())
                except (ValueError, TypeError):
                    pnl = 0.0

                # FIX SOROS-ANALYTICS: para cálculos cumulativos (drawdown, pico), usa
                # raw_profit (impacto real no saldo). Em Soros LOSS, "pnl" exibe apenas a
                # entrada base (-$25), mas raw_profit reflete o movement real (-$46.25).
                # Se raw_profit não existe (trade antigo), usa pnl como fallback.
                raw_pnl = t.get("raw_profit", pnl)

                if result == "WIN":
                    wins += 1; cur_w += 1; cur_l = 0
                    max_w = max(max_w, cur_w)
                elif result == "LOSS":
                    # FIX INC-02: empate não entra aqui — apenas LOSS real penaliza streak/contagem
                    losses += 1; cur_l += 1; cur_w = 0
                    max_l = max(max_l, cur_l)
                # EMPATE: neutro — não altera wins/losses nem streaks

                if pnl > best:  best = pnl
                if pnl < worst: worst = pnl

                cum += raw_pnl
                if cum > peak_profit: peak_profit = cum
                if cum < peak_loss:   peak_loss   = cum
                if cum > peak_for_dd: peak_for_dd = cum
                if (peak_for_dd - cum) > dd: dd = peak_for_dd - cum

                last_op = t.get("hora", last_op)

            winrate = wins / total * 100

            roi = 0.0
            if getattr(self, "initial_balance_session", 0) > 0:
                roi = (total_pf / self.initial_balance_session) * 100

            def _c(val):
                return self.colors["success"] if val >= 0 else self.colors["danger"]

            self.gs_total  .config(text=str(total))
            self.gs_wins   .config(text=str(wins),   fg=self.colors["success"])
            self.gs_losses .config(text=str(losses), fg=self.colors["danger"])
            self.gs_winrate.config(text=f"{winrate:.1f}%")
            pstr = f"+${total_pf:.2f}" if total_pf >= 0 else f"-${abs(total_pf):.2f}"
            self.gs_profit.config(text=pstr, fg=_c(total_pf))
            if hasattr(self, "gs_max_profit"):
                self.gs_max_profit.config(text=f"+${peak_profit:.2f}", fg=self.colors["success"])
            if hasattr(self, "gs_max_loss"):
                self.gs_max_loss.config(text=f"-${abs(peak_loss):.2f}", fg=self.colors["danger"])
            if best != float('-inf'):
                self.gs_best .config(text=f"+${best:.2f}",      fg=self.colors["success"])
            if worst != float('inf'):
                self.gs_worst.config(text=f"-${abs(worst):.2f}", fg=self.colors["danger"])
            self.gs_drawdown.config(text=f"-${dd:.2f}",  fg=self.colors["warning"])
            self.gs_streak_w.config(text=str(max_w))
            self.gs_streak_l.config(text=str(max_l))
            self.gs_last    .config(text=last_op)
            self.gs_roi     .config(text=f"{roi:+.2f}%", fg=_c(roi))
        except Exception:
            pass

    def update_graph(self):
        if not HAS_MATPLOTLIB:
            return
        # FREEZE FIX: não redraw matplotlib quando minimizado
        if getattr(self, "_window_minimized", False):
            return
        # PERF-05: skip se a aba Gráfico (idx=3) não está ativa
        if self._active_tab_index() != 3:
            return
        import time as _time
        _now = _time.time()
        _last = getattr(self, "_graph_last_draw", 0)
        _min_interval = 15.0 if self.is_running else 3.0
        if _now - _last < _min_interval:
            return
        self._graph_last_draw = _now
        try:
            c = self.colors
            self.ax.clear()
            self.ax.set_facecolor(c["bg_lighter"])
            self.ax.tick_params(colors=c["text_muted"], labelsize=8)
            for spine in self.ax.spines.values():
                spine.set_edgecolor(c["border"])
            self.ax.set_title("Curva de Lucro da Sessão",
                               color=c["text_main"], fontsize=10, fontweight="bold", pad=8)
            self.ax.set_xlabel("Operação #", color=c["text_muted"], fontsize=8)
            self.ax.set_ylabel("Lucro ($)", color=c["text_muted"], fontsize=8)
            self.ax.grid(color="#3a3a50", linestyle=":", linewidth=0.6, alpha=0.8)
            self.ax.axhline(y=0, color="#666688", linestyle="--", linewidth=1.0, alpha=0.7)

            # Usa balance_history se disponível, senão reconstrói dos trades
            bh = list(self.balance_history) if self.balance_history else []
            if len(bh) < 2 and self.session_trades:
                cum = 0.0
                bh  = [("Inicio", 0.0)]
                for t in self.session_trades:
                    try:
                        pnl = float(str(t.get("lucro", "0")).replace("+", "").replace("$", ""))
                    except Exception:
                        pnl = 0.0
                    # FIX SOROS-ANALYTICS: usa raw_profit (impacto real) para curva fiel ao saldo
                    cum += t.get("raw_profit", pnl)
                    bh.append((t.get("hora", ""), cum))

            if len(bh) < 2:
                self.ax.text(0.5, 0.5, "Aguardando operações...",
                             transform=self.ax.transAxes, ha="center", va="center",
                             color=c["text_muted"], fontsize=11, alpha=0.6)
                self.canvas.draw_idle()
                self._refresh_graph_stats()
                return

            y_vals = [x[1] for x in bh]
            x_vals = list(range(len(y_vals)))

            final_color = c["success"] if y_vals[-1] >= 0 else c["danger"]

            self.ax.fill_between(x_vals, y_vals, 0,
                                  where=[v >= 0 for v in y_vals],
                                  alpha=0.18, color=c["success"], interpolate=True)
            self.ax.fill_between(x_vals, y_vals, 0,
                                  where=[v < 0 for v in y_vals],
                                  alpha=0.18, color=c["danger"], interpolate=True)
            self.ax.plot(x_vals, y_vals, color=final_color,
                         linewidth=2.2, zorder=3, solid_capstyle="round")

            # Linhas de máximo lucro e máximo prejuízo
            peak_p = max(y_vals)
            peak_l = min(y_vals)
            if peak_p > 0:
                self.ax.axhline(y=peak_p, color=c["success"], linestyle="-.",
                                linewidth=0.8, alpha=0.45, label=f"Máx +${peak_p:.2f}")
            if peak_l < 0:
                self.ax.axhline(y=peak_l, color=c["danger"], linestyle="-.",
                                linewidth=0.8, alpha=0.45, label=f"Mín -${abs(peak_l):.2f}")

            # Marcadores WIN/LOSS — máximo 50 pontos para não travar
            step = max(1, len(y_vals) // 50)
            for i in range(1, len(x_vals), step):
                prev_val = y_vals[i - 1] if i > 0 else 0
                is_win   = y_vals[i] >= prev_val
                dot_col  = c["success"] if is_win else c["danger"]
                marker   = "^" if is_win else "v"
                self.ax.plot(x_vals[i], y_vals[i], marker, color=dot_col, markersize=6,
                             zorder=5, markeredgewidth=0.4,
                             markeredgecolor="white" if is_win else "#880000")

            # Anotação no último ponto
            if y_vals:
                last_val = y_vals[-1]
                self.ax.annotate(f"${last_val:+.2f}",
                                 xy=(x_vals[-1], last_val),
                                 xytext=(4, 8), textcoords="offset points",
                                 color=final_color, fontsize=8, fontweight="bold",
                                 bbox=dict(boxstyle="round,pad=0.2",
                                           fc=c["bg_card"], ec=final_color, alpha=0.85))

            # Stop Win / Stop Loss lines
            try:
                sw = float(self.entry_stop_win.get())
                sl = float(self.entry_stop_loss.get())
                if sw > 0:
                    self.ax.axhline(y=sw,  color=c["success"], linestyle=":",
                                    linewidth=1.2, alpha=0.6, label=f"Stop Win +${sw:.0f}")
                if sl > 0:
                    self.ax.axhline(y=-sl, color=c["danger"],  linestyle=":",
                                    linewidth=1.2, alpha=0.6, label=f"Stop Loss -${sl:.0f}")
            except Exception:
                pass

            self.ax.legend(loc="upper left", fontsize=7,
                           facecolor=c["bg_card"], labelcolor=c["text_muted"],
                           framealpha=0.7, edgecolor=c["border"])

            self.canvas.draw_idle()
            self._refresh_graph_stats()
        except Exception:
            pass

    # =========================================================================
    # STREAK VISUAL
    # =========================================================================

    def _draw_streak(self):
        try:
            canvas = self.streak_canvas
            canvas.delete("all")
            if not self._streak_history:
                canvas.create_text(5, 11, anchor="w", text="— sem operações —",
                                   fill=self.colors["text_muted"], font=("Segoe UI", 9))
            else:
                r, gap, x = 8, 5, 10
                for result in self._streak_history:
                    color  = self.colors["success"] if result == "W" else self.colors["danger"]
                    border = "#00b050" if result == "W" else "#c62828"
                    canvas.create_oval(x-r, 11-r, x+r, 11+r, fill=color, outline=border, width=1)
                    x += (r * 2) + gap
                canvas.config(width=max(220, x + 4))

            # Alerta de sequência de losses
            loss_streak = 0
            for res in reversed(self._streak_history):
                if res == "L": loss_streak += 1
                else:          break

            if loss_streak >= 3:
                self.lbl_streak_alert.config(
                    text=f"⚠️ {loss_streak} losses seguidos!", fg=self.colors["danger"])
                self.streak_card.config(bg="#3a1020")
                self.root.after(500, lambda: self.streak_card.config(bg=self.colors["bg_card"]))
            elif loss_streak == 2:
                self.lbl_streak_alert.config(text="⚡ 2 losses seguidos", fg=self.colors["warning"])
                self.streak_card.config(bg=self.colors["bg_card"])
            else:
                self.lbl_streak_alert.config(text="", fg=self.colors["success"])
                self.streak_card.config(bg=self.colors["bg_card"])
        except Exception:
            pass

    # =========================================================================
    # GRÁFICO AO VIVO DE ENTRADAS (Fix #6)
    # =========================================================================

    def _redraw_live_entries(self):
        """Redesenha o canvas de entradas ao vivo com call/put e resultado colorido."""
        try:
            canvas = self.live_canvas
            canvas.delete("all")
            c = self.colors
            w = canvas.winfo_width()
            h = canvas.winfo_height()
            if w < 10 or h < 10:
                return
            if not self._live_entries:
                canvas.create_text(w // 2, h // 2,
                    text="As entradas aparecerão aqui ao vivo",
                    fill=c["text_muted"], font=("Segoe UI", 10))
                return

            # Linha central (zero P&L)
            mid_y = h // 2
            canvas.create_line(0, mid_y, w, mid_y, fill=c["border"],
                                dash=(4, 4), width=1)

            entries = self._live_entries[-30:]  # máximo 30 entradas
            n       = len(entries)
            cell_w  = max(40, min(60, (w - 20) // max(n, 1)))
            start_x = 10

            # Calcula P&L cumulativo
            cum = 0.0
            cum_vals = []
            for e in entries:
                try:
                    val = float(str(e.get("lucro","0")).replace("+","").replace("$","").replace("−","-"))
                except Exception:
                    val = 0.0
                cum += val
                cum_vals.append(cum)

            # Escala Y
            max_abs = max(abs(v) for v in cum_vals) if cum_vals else 1.0
            max_abs = max(max_abs, 1.0)
            scale_y = (h * 0.35) / max_abs

            # Pontos da curva
            pts = []
            for i, (e, cv) in enumerate(zip(entries, cum_vals)):
                x = start_x + i * cell_w + cell_w // 2
                y = mid_y - cv * scale_y
                pts.append((x, y))

            # Desenha linha de P&L
            if len(pts) >= 2:
                flat_pts = [v for pt in pts for v in pt]
                canvas.create_line(*flat_pts, fill=c["secondary"],
                                   width=2, smooth=True)

            # Desenha cada entrada
            r = 14
            for i, (e, (px, py)) in enumerate(zip(entries, pts)):
                direction = e.get("dir", "").upper()
                result    = e.get("result", "")
                hora      = e.get("hora", "")
                ativo     = e.get("ativo", "")
                lucro     = e.get("lucro", "")

                is_call   = direction in ("CALL", "UP", "↑")
                is_win    = result == "WIN"

                # Círculo de resultado (verde=win, vermelho=loss)
                fill_c  = c["success"] if is_win else c["danger"]
                border_c = "#00b050" if is_win else "#c62828"
                canvas.create_oval(px-r, py-r, px+r, py+r,
                                   fill=fill_c, outline=border_c, width=2)

                # Seta de direção (↑ call, ↓ put)
                arrow_txt = "↑" if is_call else "↓"
                canvas.create_text(px, py, text=arrow_txt,
                                   fill="white", font=("Consolas", 12, "bold"))

                # Hora embaixo
                canvas.create_text(px, h - 24, text=hora[-5:] if hora else "",
                                   fill=c["text_muted"], font=("Segoe UI", 7))
                # Ativo embaixo
                canvas.create_text(px, h - 12, text=ativo[:6] if ativo else "",
                                   fill=c["text_muted"], font=("Segoe UI", 7))
                # Lucro acima
                lbl_y = py - r - 12
                lbl_y = max(12, min(lbl_y, h - 50))
                canvas.create_text(px, lbl_y, text=lucro,
                                   fill=fill_c, font=("Segoe UI", 7, "bold"))

            # Legenda
            canvas.create_text(w - 60, 12, text="↑ CALL  ↓ PUT",
                               fill=c["text_muted"], font=("Segoe UI", 8))
            canvas.create_text(w - 60, 24, text=f"🟢 WIN  🔴 LOSS",
                               fill=c["text_muted"], font=("Segoe UI", 8))

            # P&L acumulado no canto
            if cum_vals:
                final_pnl = cum_vals[-1]
                pnl_color = c["success"] if final_pnl >= 0 else c["danger"]
                sign = "+" if final_pnl >= 0 else ""
                canvas.create_text(6, 12, anchor="w",
                    text=f"P&L: {sign}${final_pnl:.2f}",
                    fill=pnl_color, font=("Segoe UI", 9, "bold"))
        except Exception:
            pass

    # =========================================================================
    # STRATEGY DASHBOARD HELPERS
    # =========================================================================

    def _clear_strategy_dashboard(self):
        """Limpa a tabela de estratégias da sessão."""
        try:
            for item in self.tree_strat.get_children():
                self.tree_strat.delete(item)
        except Exception:
            pass

    def _clear_strategy_dashboard_all(self):
        """Zera histórico permanente de estratégias (apaga o JSON no disco)."""
        from tkinter import messagebox as _mb
        if not _mb.askyesno("Confirmar", "Zerar todo o histórico de estratégias?\nEsta ação não pode ser desfeita."):
            return
        try:
            import os as _os
            _base = _os.path.dirname(_os.path.abspath(__file__))
            _path = _os.path.join(_base, "strategy_perf.json")
            if _os.path.exists(_path):
                _os.remove(_path)
            for item in self.tree_strat.get_children():
                self.tree_strat.delete(item)
            self._append_log("🗑️ Histórico de estratégias zerado.", "WARN")
        except Exception as e:
            self._append_log(f"Erro ao zerar histórico: {e}", "ERROR")

    def _sort_strat_tree(self, col: str):
        """Ordena a tabela de estratégias pela coluna clicada."""
        try:
            items = [(self.tree_strat.set(k, col), k) for k in self.tree_strat.get_children("")]
            reverse = (self._strat_sort_col == col and not self._strat_sort_rev)
            self._strat_sort_col = col
            self._strat_sort_rev = reverse

            def _key(x):
                v = x[0]
                try:
                    return float(str(v).replace("%", ""))
                except Exception:
                    return v.lower()

            items.sort(key=_key, reverse=reverse)
            for i, (_, k) in enumerate(items):
                self.tree_strat.move(k, "", i)
        except Exception:
            pass

    # =========================================================================
    # TABELA DE HISTÓRICO
    # =========================================================================

    def add_to_table(self, hora, asset, direction, result, profit, tag, detail=""):
        try:
            self.tree.insert("", 0, values=(hora, asset, direction, result, profit, detail),
                             tags=(tag,))
            # PERF FIX: contador local evita get_children() O(n) a cada insert
            self._table_row_count = getattr(self, "_table_row_count", 0) + 1
            if self._table_row_count > 500:
                children = self.tree.get_children()
                if children:
                    self.tree.delete(children[-1])
                self._table_row_count = 500
            # Atualiza footer
            self._update_history_footer()
        except Exception:
            pass

    def _update_history_footer(self):
        """Atualiza o rodapé de totais do histórico.
        PERF FIX: usa win_count/loss_count em cache — não itera session_trades."""
        try:
            total  = self.win_count + self.loss_count
            wins   = self.win_count
            losses = self.loss_count
            wr     = (wins / total * 100) if total > 0 else 0.0
            pnl    = self.profit_session
            c      = self.colors
            self._hist_ft_ops   .config(text=f"{total} ops")
            self._hist_ft_wins  .config(text=f"{wins}W")
            self._hist_ft_losses.config(text=f"{losses}L")
            self._hist_ft_wr    .config(text=f"{wr:.1f}%",
                fg=c["success"] if wr >= 60 else c["warning"] if wr >= 50 else c["danger"])
            sign = "+" if pnl >= 0 else ""
            self._hist_ft_pnl.config(
                text=f"P&L: {sign}${pnl:.2f}",
                fg=c["success"] if pnl >= 0 else c["danger"])
        except Exception:
            pass

    def _filter_history_table(self, mode):
        """Filtra as linhas visíveis do Treeview de histórico."""
        try:
            today = datetime.now().strftime("%H:%M")
            for item in self.tree.get_children():
                vals = self.tree.item(item, "values")
                result = vals[3] if len(vals) > 3 else ""
                hora   = vals[0] if len(vals) > 0 else ""
                tags   = self.tree.item(item, "tags")
                base_tag = "win" if "win" in tags else "loss"
                if mode == "Todos":
                    self.tree.item(item, tags=(base_tag,))
                elif mode == "WIN" and result != "WIN":
                    self.tree.item(item, tags=(f"{base_tag}_faded",))
                elif mode == "LOSS" and result != "LOSS":
                    self.tree.item(item, tags=(f"{base_tag}_faded",))
                elif mode == "Hoje":
                    # Simplificação: mostra todos (filtro real requer data completa)
                    self.tree.item(item, tags=(base_tag,))
                else:
                    self.tree.item(item, tags=(base_tag,))
        except Exception:
            pass

    def _export_history_csv(self):
        """Exporta o histórico de trades da sessão para CSV."""
        try:
            from tkinter import filedialog as _fd
            path = _fd.asksaveasfilename(
                defaultextension=".csv",
                filetypes=[("CSV", "*.csv")],
                initialfile=f"historico_{datetime.now().strftime('%Y%m%d_%H%M')}.csv")
            if not path:
                return
            lines = ["Hora,Ativo,Direcao,Resultado,Lucro,Detalhes"]
            for t in self.session_trades:
                row = ",".join([
                    str(t.get("hora", "")), str(t.get("ativo", "")),
                    str(t.get("dir", "")),  str(t.get("result", "")),
                    str(t.get("lucro", "")),str(t.get("info", "").replace(",", ";"))
                ])
                lines.append(row)
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
            self._append_log(f"💾 Histórico exportado: {path}", "SUCCESS")
        except Exception as e:
            self._append_log(f"⚠️ Falha ao exportar: {e}", "WARN")

    def _tick_live_mgmt(self):
        """Atualiza o card de gestão ativa no Monitor ao vivo."""
        try:
            mgmt = self.combo_management.get() if hasattr(self, "combo_management") else "—"
            self._live_mgmt_lbl.config(text=mgmt)
            # Fase BUSTERS se ativo
            if mgmt == "BUSTERS" and hasattr(self, "lbl_busters_status"):
                phase_txt = self.lbl_busters_status.cget("text") if self.lbl_busters_status else ""
                self._live_phase_lbl.config(text=phase_txt[:50])
            elif mgmt == "REGENESIS TOP" and hasattr(self, "lbl_regenesis_status"):
                phase_txt = self.lbl_regenesis_status.cget("text") if self.lbl_regenesis_status else ""
                self._live_phase_lbl.config(text=phase_txt[:50])
            elif mgmt in ("ORION VAULT TURBO", "ORION HYBRID MATRIX") and hasattr(self, "lbl_orion_status"):
                phase_txt = self.lbl_orion_status.cget("text") if self.lbl_orion_status else ""
                self._live_phase_lbl.config(text=phase_txt[:50])
            else:
                self._live_phase_lbl.config(text="")
        except Exception:
            pass
        self.root.after(5000, self._tick_live_mgmt)  # PERF: 5s (era 3s)

    def _update_live_monitor(self, msg: dict):
        """Atualiza o painel Monitor com dados do último trade."""
        try:
            asset     = msg.get("asset", "?")
            direction = msg.get("direction", "?")
            result    = msg.get("result", "?")
            profit    = msg.get("profit", 0.0)
            detail    = msg.get("detail", "")
            hora      = msg.get("hora", datetime.now().strftime("%H:%M:%S"))
            strategy  = msg.get("strategy", "—")

            c = self.colors
            dir_color = c["success"] if direction.upper() in ("CALL", "UP") else c["danger"]
            res_color = c["success"] if result == "WIN" else c["danger"]
            pnl_color = c["success"] if profit >= 0 else c["danger"]
            dir_txt = "↑ CALL" if direction.upper() in ("CALL", "UP") else "↓ PUT"
            pnl_txt = f"+${profit:.2f}" if profit > 0 else f"-${abs(profit):.2f}"

            self.lbl_live_asset.config(text=f"{asset}")
            self.lbl_live_dir.config(text=dir_txt, fg=dir_color)
            self.lbl_live_result.config(
                text=f"{'✅ WIN' if result=='WIN' else '❌ LOSS'}",
                fg=res_color)
            self._live_profit_lbl.config(text=pnl_txt, fg=pnl_color)
            self._live_strat_lbl.config(text=strategy or "—")
            self._live_time_lbl.config(text=hora)

            # Valor da entrada atual
            try:
                amount = self.next_trade_amount if hasattr(self, "next_trade_amount") else "—"
            except Exception:
                amount = "—"
            self._live_amount_lbl.config(text=f"${abs(profit):.2f}")

            # Adiciona na mini-tabela
            tag = "lw" if result == "WIN" else "ll"
            self._live_tree.insert("", 0,
                values=(hora, asset, dir_txt, result, pnl_txt, detail[:30]),
                tags=(tag,))
            children = self._live_tree.get_children()
            if len(children) > 50:
                self._live_tree.delete(children[-1])
        except Exception:
            pass

    def _sort_analytics_tree(self, tree, col):
        """Ordena uma treeview de analytics por coluna."""
        try:
            items = [(tree.set(k, col), k) for k in tree.get_children("")]
            try:
                items.sort(key=lambda x: float(str(x[0]).replace("%","").replace("$","").replace("+","")), reverse=True)
            except Exception:
                items.sort(reverse=True)
            for idx, (_, k) in enumerate(items):
                tree.move(k, "", idx)
        except Exception:
            pass

    def _on_tab_changed(self, event=None):
        """Chamado ao trocar de aba — atualiza gráfico/analytics/inteligência.
        PERF-04: corrigido elif duplicado (idx==4 aparecia duas vezes, bloco analytics nunca rodava).
        Agora cada índice tem seu próprio branch correto."""
        try:
            nb  = self._info_tabs
            idx = nb.index(nb.select())
            # 0=Histórico 1=Logs 2=Estratégias 3=Gráfico&Stats 4=Intel&Analytics
            # 5=Calibração IA 6=Banco de Dados 7=Ao Vivo
            if idx == 3:
                # Força graph redraw ao abrir aba (bypass throttle de 15s)
                self._graph_last_draw = 0
                self.root.after(80, self.update_graph)
            elif idx == 4:
                # Força intel ranking E analytics ao abrir aba (ambos invalidados)
                self._intel_ranking_last = 0
                self._analytics_cache_size = -1
                self.root.after(80, self._refresh_intel_ranking)
                self.root.after(200, self._refresh_analytics)
            elif idx == 5:
                # Força refresh da calibração da IA ao abrir aba (invalida throttle)
                self._ai_calib_last = 0
                self.root.after(80, self._refresh_ai_calibration)
            elif idx == 7:
                # Aba Ao Vivo: garante que o canvas redesenhe ao voltar a ficar visível
                self.root.after(80, self._redraw_live_chart)
        except Exception:
            pass

    def _active_tab_index(self) -> int:
        """Retorna o índice da aba atualmente visível. Retorna -1 em caso de erro."""
        try:
            nb = self._info_tabs
            return nb.index(nb.select())
        except Exception:
            return -1

    def _refresh_intel_ranking(self):
        """Atualiza o ranking de ativos por WR — sessão atual + histórico catalogador.
        PERFORMANCE FIX: throttle de 5s + só roda quando a aba Intel está visível."""
        # FREEZE FIX: não processa quando minimizado
        if getattr(self, "_window_minimized", False):
            return
        # PERF-05: skip se a aba Intel (idx=4) não está ativa
        if self._active_tab_index() != 4:
            return
        try:
            import time as _time
            _now = _time.time()
            _last = getattr(self, "_intel_ranking_last", 0)
            if _now - _last < 5.0:
                return  # throttle: máximo 1 refresh a cada 5 segundos
            self._intel_ranking_last = _now

            from collections import defaultdict
            c = self.colors
            trades = self.session_trades

            # ── 1 passagem única: calcula tudo junto ──────────────────────────
            asset_stats = defaultdict(lambda: {"wins": 0, "losses": 0, "profit": 0.0,
                                               "cur_streak": 0, "cur_dir": None})
            total_wins   = 0
            total_profit = 0.0
            for t in trades:
                ativo  = t.get("ativo", "?")
                result = t.get("result", "?")
                try:
                    pnl = float(str(t.get("lucro","0")).replace("+","").replace("$","").replace("R","").strip())
                except (ValueError, TypeError):
                    pnl = 0.0
                # FIX SOROS-ANALYTICS: usa raw_profit para P&L real por ativo
                raw_pnl = t.get("raw_profit", pnl)
                is_win = result == "WIN"
                if is_win:
                    total_wins += 1
                total_profit += raw_pnl
                s = asset_stats[ativo]
                if is_win:
                    s["wins"] += 1
                    s["cur_dir"]    = "W"
                    s["cur_streak"] = s["cur_streak"] + 1 if s["cur_dir"] == "W" else 1
                else:
                    s["losses"] += 1
                    s["cur_dir"]    = "L"
                    s["cur_streak"] = s["cur_streak"] + 1 if s["cur_dir"] == "L" else 1
                s["profit"] += raw_pnl

            for item in self._intel_tree.get_children():
                self._intel_tree.delete(item)

            ranked = sorted(asset_stats.items(),
                            key=lambda x: (x[1]["wins"] / max(1, x[1]["wins"] + x[1]["losses"]),
                                           x[1]["profit"]),
                            reverse=True)

            total_ops = len(trades)

            for pos, (ativo, s) in enumerate(ranked, 1):
                t_tot    = s["wins"] + s["losses"]
                wr       = s["wins"] / t_tot * 100 if t_tot > 0 else 0.0
                pnl_s    = f"+${s['profit']:.2f}" if s["profit"] >= 0 else f"-${abs(s['profit']):.2f}"
                cur_d    = s["cur_dir"]
                cur_n    = s["cur_streak"]
                streak_s = f"{'🟢' if cur_d=='W' else '🔴'}{cur_n}×" if cur_d else "—"
                if wr >= 65 and t_tot >= 3:   rec = "✅ Priorizar"
                elif wr >= 55 and t_tot >= 2: rec = "👍 Bom"
                elif wr < 40 and t_tot >= 2:  rec = "⛔ Evitar"
                elif t_tot < 2:               rec = "⏳ Poucos dados"
                else:                          rec = "⚠️ Neutro"
                tag = "itop" if wr >= 65 else "iok" if wr >= 50 else ("ibad" if t_tot >= 2 else "ineutral")
                self._intel_tree.insert("", tk.END,
                    values=(pos, ativo, t_tot, f"{wr:.1f}%", streak_s, pnl_s, rec),
                    tags=(tag,))

            # PERF-03: _intel_hist_tree rebuild movido para FORA do loop de ativos.
            # Antes: limpa+recria a árvore N vezes (N=qtd de ativos) — O(n²) de ops Treeview.
            # Agora: 1 clear + 1 populate — independente do número de ativos.
            for item in self._intel_hist_tree.get_children():
                self._intel_hist_tree.delete(item)
            try:
                cat = getattr(self._engine, "_cataloger_perf", {}) or {}
                hist_rows = []
                for key, data in cat.items():
                    if key == "__by_strategy__":
                        continue
                    ativo_h = key.split("::")[0] if "::" in key else key
                    w_h  = data.get("wins",   0)
                    l_h  = data.get("losses", 0)
                    t_h  = w_h + l_h
                    if t_h < 5: continue
                    wr_h = w_h / t_h * 100
                    hist_rows.append((ativo_h, t_h, wr_h))
                # Agrega por ativo (pode ter múltiplas estratégias)
                from collections import defaultdict as _dd
                agg = _dd(lambda: {"ops": 0, "wins_w": 0.0})
                for ativo_h, t_h, wr_h in hist_rows:
                    agg[ativo_h]["ops"]    += t_h
                    agg[ativo_h]["wins_w"] += wr_h * t_h  # média ponderada
                hist_final = []
                for ativo_h, d in agg.items():
                    if d["ops"] > 0:
                        avg_wr = d["wins_w"] / d["ops"]
                        hist_final.append((ativo_h, d["ops"], avg_wr))
                hist_final.sort(key=lambda x: x[2], reverse=True)
                for ativo_h, ops, wr_h in hist_final[:20]:
                    if wr_h >= 62:  rec_h = "🏆 Top histórico"
                    elif wr_h >= 55: rec_h = "✅ Bom histórico"
                    elif wr_h < 45:  rec_h = "⛔ Histórico ruim"
                    else:            rec_h = "⚠️ Neutro"
                    tag_h = "itop" if wr_h >= 62 else "iok" if wr_h >= 50 else "ibad"
                    self._intel_hist_tree.insert("", tk.END,
                        values=(ativo_h, ops, f"{wr_h:.1f}%", "—", rec_h),
                        tags=(tag_h,))
            except Exception:
                pass

            # ── Painel direito: resumo + alertas ──────────────────────────────
            wr_s = total_wins / total_ops * 100 if total_ops > 0 else 0.0
            pstr = f"+${total_profit:.2f}" if total_profit >= 0 else f"-${abs(total_profit):.2f}"
            if hasattr(self, "_il_ops"):
                self._il_ops   .config(text=str(total_ops))
                self._il_wr    .config(text=f"{wr_s:.1f}%",
                                       fg=c["success"] if wr_s >= 55 else c["warning"] if wr_s >= 45 else c["danger"])
                self._il_profit.config(text=pstr,
                                       fg=c["success"] if total_profit >= 0 else c["danger"])
                if ranked:
                    best_a  = ranked[0][0]
                    worst_a = next((a for a, s in reversed(ranked)
                                   if s["wins"]+s["losses"] >= 2), ranked[-1][0])
                    self._il_best .config(text=best_a)
                    self._il_worst.config(text=worst_a)

            # Recomendação
            if ranked:
                top3 = [a for a, s in ranked[:3]
                        if s["wins"]/max(1,s["wins"]+s["losses"]) >= 0.55]
                avoid = [a for a, s in ranked
                         if s["wins"]/max(1,s["wins"]+s["losses"]) < 0.40
                         and s["wins"]+s["losses"] >= 2]
                rec_parts = []
                if top3:    rec_parts.append(f"✅ Priorizar: {', '.join(top3[:3])}")
                if avoid:   rec_parts.append(f"⛔ Evitar: {', '.join(avoid[:2])}")
                if not rec_parts: rec_parts.append("📊 Dados ainda insuficientes para recomendação.")
                self._intel_rec_var.set("\n".join(rec_parts))
            else:
                self._intel_rec_var.set("Sem operações ainda.")

            # Alertas
            alerts = []
            cur_l = 0
            for t in reversed(trades):
                if t.get("result") != "WIN": cur_l += 1
                else: break
            if cur_l >= 4:
                alerts.append(f"🚨 {cur_l} losses consecutivos!")
            elif cur_l >= 2:
                alerts.append(f"⚠️ {cur_l} losses seguidos")
            if wr_s < 40 and total_ops >= 10:
                alerts.append(f"📉 WR abaixo de 40% ({wr_s:.0f}%)")
            if hasattr(self, "_intel_alert_var"):
                self._intel_alert_var.set("\n".join(alerts) if alerts else "✅ Nenhum alerta")

        except Exception:
            pass

    def _refresh_ai_calibration(self):
        """Atualiza a aba 'Calibração IA' — agrega self._engine._ai_decision_log
        (preenchido em _ai_llm_validate_entry + liquidado no motor) em:
        (1) tabela por faixa de probabilidade prevista vs. win rate real,
        (2) tabela por par ativo+estratégia,
        (3) card resumo (erro médio absoluto e viés otimista/pessimista).
        Throttle de 5s + só roda quando a aba está visível, mesmo padrão de
        _refresh_intel_ranking."""
        if getattr(self, "_window_minimized", False):
            return
        # A aba "Calibração IA" é a de índice 5 (ver _on_tab_changed).
        if self._active_tab_index() != 5:
            return
        try:
            import time as _time
            _now = _time.time()
            _last = getattr(self, "_ai_calib_last", 0)
            if _now - _last < 5.0:
                return
            self._ai_calib_last = _now

            c = self.colors
            log = getattr(self._engine, "_ai_decision_log", {}) or {}

            # ── Achata todas as previsões JÁ RESOLVIDAS (outcome != None) ──────
            resolved = []  # (cat_key, prob, outcome_bool)
            for cat_key, entries in log.items():
                for d in entries:
                    if d.get("outcome") is not None:
                        resolved.append((cat_key, int(d.get("prob", 0)), bool(d["outcome"])))

            for item in self._calib_tree.get_children():
                self._calib_tree.delete(item)
            for item in self._calib_pair_tree.get_children():
                self._calib_pair_tree.delete(item)

            if not resolved:
                self._calib_tree.insert("", tk.END,
                    values=("Sem dados ainda", "0", "—", "—", "—"), tags=("cneutral",))
                self._cal_n_total.config(text="0")
                self._cal_mae.config(text="—")
                self._cal_bias.config(text="—")
                return

            def _tag_for_delta(delta):
                if delta <= 5:  return "cgood"
                if delta <= 15: return "cok"
                return "cbad"

            # ── (1) Por faixa de probabilidade ──────────────────────────────
            buckets = [(0, 20), (20, 40), (40, 60), (60, 80), (80, 101)]
            for lo, hi in buckets:
                bucket_items = [(p, w) for _, p, w in resolved if lo <= p < hi]
                if not bucket_items:
                    continue
                n = len(bucket_items)
                prob_avg = sum(p for p, _ in bucket_items) / n
                wr_real = sum(1 for _, w in bucket_items if w) / n * 100
                delta = abs(prob_avg - wr_real)
                faixa_lbl = f"{lo}-{min(hi, 100)}%"
                self._calib_tree.insert("", tk.END, values=(
                    faixa_lbl, n, f"{prob_avg:.1f}%", f"{wr_real:.1f}%", f"{delta:.1f}pp"
                ), tags=(_tag_for_delta(delta),))

            # ── (2) Por ativo+estratégia (mín. 5 amostras) ──────────────────
            from collections import defaultdict as _dd
            by_pair = _dd(list)
            for cat_key, p, w in resolved:
                by_pair[cat_key].append((p, w))
            pair_rows = []
            for cat_key, items in by_pair.items():
                n = len(items)
                if n < 5:
                    continue
                prob_avg = sum(p for p, _ in items) / n
                wr_real = sum(1 for _, w in items if w) / n * 100
                delta = abs(prob_avg - wr_real)
                pair_rows.append((cat_key, n, prob_avg, wr_real, delta))
            pair_rows.sort(key=lambda r: r[1], reverse=True)  # maior amostra primeiro
            for cat_key, n, prob_avg, wr_real, delta in pair_rows[:40]:
                self._calib_pair_tree.insert("", tk.END, values=(
                    cat_key, n, f"{prob_avg:.1f}%", f"{wr_real:.1f}%", f"{delta:.1f}pp"
                ), tags=(_tag_for_delta(delta),))
            if not pair_rows:
                self._calib_pair_tree.insert("", tk.END,
                    values=("Amostra insuficiente por par (<5 cada)", "", "", "", ""))

            # ── (3) Resumo geral: MAE + viés (otimista/pessimista) ──────────
            n_total = len(resolved)
            mae = sum(abs(p - (100 if w else 0)) for _, p, w in resolved) / n_total
            prob_avg_all = sum(p for _, p, _ in resolved) / n_total
            wr_real_all = sum(1 for _, _, w in resolved if w) / n_total * 100
            bias = prob_avg_all - wr_real_all
            self._cal_n_total.config(text=str(n_total))
            self._cal_mae.config(text=f"{mae:.1f}pp",
                                  fg=c["success"] if mae <= 15 else c["warning"] if mae <= 25 else c["danger"])
            if abs(bias) < 3:
                bias_txt, bias_fg = "neutro", c["success"]
            elif bias > 0:
                bias_txt, bias_fg = f"otimista (+{bias:.1f}pp)", c["danger"]
            else:
                bias_txt, bias_fg = f"pessimista ({bias:.1f}pp)", c["warning"]
            self._cal_bias.config(text=bias_txt, fg=bias_fg)

        except Exception:
            pass

    def _toggle_debug_mode(self):
        """Aplica o Modo Debug imediatamente (mesmo com o robô já rodando).

        Ligado: mostra códigos de erro e termos técnicos no log.
        Desligado (padrão): mostra só informações normais para o operador."""
        try:
            enabled = self.debug_mode.get()
            self._send_cmd({"cmd": "UPDATE_CONFIG", "key": "debug_mode", "value": enabled})
            estado = "ATIVADO — exibindo detalhes técnicos" if enabled else "desativado — log normal"
            self._append_log(f"🐞 Modo Debug {estado}", "SUCCESS")
        except Exception as e:
            self._append_log(f"⚠️ Erro ao aplicar Modo Debug: {e}", "WARN")

    def _apply_top_assets_runtime_config(self):
        """Aplica o filtro dinâmico Top Ativos no engine já em execução."""
        try:
            enabled = bool(getattr(self, "var_top_assets_auto", None)
                           and self.var_top_assets_auto.get())
            after_ops = (getattr(self, "entry_top_assets_after_ops", None)
                         and self.entry_top_assets_after_ops.get() or "30")
            min_wr = (getattr(self, "entry_top_assets_min_wr", None)
                      and self.entry_top_assets_min_wr.get() or "70")
            min_assets = (getattr(self, "entry_top_assets_min_assets", None)
                          and self.entry_top_assets_min_assets.get() or "20")
            for key, value in [
                ("use_top_assets_filter", enabled),
                ("top_assets_after_ops", after_ops),
                ("top_assets_min_wr", min_wr),
                ("top_assets_min_assets", min_assets),
            ]:
                self._send_cmd({"cmd": "UPDATE_CONFIG", "key": key, "value": value})
            if hasattr(self, "_intel_top_var"):
                self._intel_top_var.set(str(min_assets))
            state = "ativado" if enabled else "desativado"
            self._append_log(
                f"🎯 Top Ativos {state}: após {after_ops} ops | WR alvo {min_wr}% | mínimo {min_assets} ativos",
                "SUCCESS")
        except Exception as e:
            self._append_log(f"⚠️ Erro ao aplicar Top Ativos: {e}", "WARN")

    def _apply_intel_top_assets(self):
        """Aplica os top-N ativos da sessão atual no limitador."""
        try:
            from collections import defaultdict
            n = int(self._intel_top_var.get() or "5")
            trades = self.session_trades
            if not trades:
                self._append_log("🎯 Top Ativos: sem operações para rankear.", "WARN")
                return
            asset_stats = defaultdict(lambda: {"wins": 0, "losses": 0, "profit": 0.0})
            for t in trades:
                ativo = t.get("ativo", "?")
                if t.get("result") == "WIN": asset_stats[ativo]["wins"] += 1
                else:                        asset_stats[ativo]["losses"] += 1
                try:
                    raw_profit = t.get("profit", t.get("lucro", 0.0))
                    if isinstance(raw_profit, str):
                        raw_profit = raw_profit.replace("R$", "").replace("$", "").replace("+", "").replace(",", ".")
                    asset_stats[ativo]["profit"] += float(raw_profit or 0.0)
                except Exception:
                    pass
            ranked = sorted(asset_stats.items(),
                            key=lambda x: (
                                x[1]["profit"] > 0,
                                x[1]["wins"]/max(1, x[1]["wins"]+x[1]["losses"]),
                                x[1]["wins"] + x[1]["losses"],
                                x[1]["profit"],
                            ),
                            reverse=True)
            top_assets = []
            for a, s in ranked:
                ops = s["wins"] + s["losses"]
                wr = s["wins"] / max(1, ops) * 100.0
                # Exige mínimo 2 ops e profit>0 e WR>=50%
                if ops >= 2 and s.get("profit", 0.0) > 0 and wr >= 50.0:
                    top_assets.append(a)
                if len(top_assets) >= n:
                    break
            if not top_assets:
                # Fallback: apenas ativos com profit positivo (sem mínimo de ops)
                top_assets = [a for a, s in ranked if s.get("profit", 0.0) > 0][:n]
            if not top_assets:
                self._append_log("🎯 Top Ativos: nenhum ativo com profit positivo na sessão.", "WARN")
                return
            if hasattr(self, "var_asset_limiter"):
                self.var_asset_limiter.set(True)
            if hasattr(self, "entry_asset_limit"):
                self.entry_asset_limit.delete(0, "end")
                self.entry_asset_limit.insert(0, str(n))
            self._append_log(f"🎯 Top Ativos: priorizando top {len(top_assets)} sessão → {', '.join(top_assets)}", "SUCCESS")
            if hasattr(self, "var_asset_whitelist"):
                self.var_asset_whitelist.set(True)
            if hasattr(self, "txt_asset_whitelist"):
                self.txt_asset_whitelist.delete("1.0", "end")
                self.txt_asset_whitelist.insert("1.0", ", ".join(top_assets))
            self._send_cmd({"cmd": "SET_ASSET_WHITELIST", "assets": top_assets})
        except Exception:
            pass

    def _apply_intel_hist_assets(self):
        """Aplica os top-N ativos do histórico (catalogador) no limitador."""
        try:
            from collections import defaultdict
            n = int(self._intel_top_var.get() or "5")
            cat = getattr(self._engine, "_cataloger_history", {}) or {}
            if not cat:
                self._append_log("🎯 Top Ativos: histórico vazio, sem dados para rankear.", "WARN")
                return
            agg = defaultdict(lambda: {"ops": 0, "wins_w": 0.0})
            for key, data in cat.items():
                ativo = key.split("::")[0] if "::" in key else key
                w_h = data.get("wins", 0)
                l_h = data.get("losses", 0)
                t_h = w_h + l_h
                if t_h < 5: continue
                wr_h = w_h / t_h * 100
                agg[ativo]["ops"]    += t_h
                agg[ativo]["wins_w"] += wr_h * t_h
            hist_final = [(a, d["wins_w"]/d["ops"]) for a, d in agg.items() if d["ops"] > 0]
            hist_final.sort(key=lambda x: x[1], reverse=True)
            top_assets = [a for a, _ in hist_final[:n]]
            if not top_assets:
                self._append_log("🎯 Top Ativos histórico: nenhum ativo com dados suficientes.", "WARN")
                return
            if hasattr(self, "var_asset_limiter"):
                self.var_asset_limiter.set(True)
            if hasattr(self, "entry_asset_limit"):
                self.entry_asset_limit.delete(0, "end")
                self.entry_asset_limit.insert(0, str(n))
            self._append_log(f"📚 Top Ativos histórico: priorizando → {', '.join(top_assets)}", "SUCCESS")
            self._send_cmd({"cmd": "SET_ASSET_WHITELIST", "assets": top_assets})
        except Exception:
            pass

    def _refresh_analytics(self):
        """Atualiza as tabelas e insights do painel Analytics.

        PERFORMANCE FIX: cache incremental — só reprocessa quando session_trades
        cresceu E o intervalo mínimo passou (8s). Evita O(n) a cada 10 trades.
        PERF-05: skip se a aba Intel/Analytics (idx=4) não está ativa.
        """
        # FREEZE FIX: não processa quando minimizado
        if getattr(self, "_window_minimized", False):
            return
        # PERF-05: skip se a aba Intel (idx=4) não está ativa
        if self._active_tab_index() != 4:
            return
        try:
            trades = self.session_trades
            if not trades:
                return

            import time as _time
            now_ms = int(_time.time() * 1000)
            current_size = len(trades)

            # ── Cache hit: não reprocessa se nada mudou ou muito recente ──────
            _min_interval = getattr(self, "_analytics_min_interval", 8000)
            _last_size    = getattr(self, "_analytics_cache_size",  -1)
            _last_ms      = getattr(self, "_analytics_last_ms",      0)

            if (current_size == _last_size and
                    (now_ms - _last_ms) < _min_interval):
                return  # sem mudanças desde o último refresh — pula

            # ── Rebuild cache: 1 passagem única para todas as stats ──────────
            from collections import defaultdict
            asset_stats = defaultdict(lambda: {"wins": 0, "losses": 0, "profit": 0.0})
            hour_stats  = defaultdict(lambda: {"wins": 0, "losses": 0, "profit": 0.0})
            strat_stats = defaultdict(lambda: {"wins": 0, "losses": 0, "profit": 0.0})

            total_wins = 0
            # Itera apenas os trades NOVOS se o cache já existe
            _cache = getattr(self, "_analytics_cache", {})
            start_idx = _cache.get("_processed_idx", 0) if _cache else 0

            # Carrega stats existentes do cache
            if _cache and start_idx > 0:
                asset_stats.update({k: dict(v) for k, v in _cache.get("asset", {}).items()})
                hour_stats.update( {k: dict(v) for k, v in _cache.get("hour",  {}).items()})
                strat_stats.update({k: dict(v) for k, v in _cache.get("strat", {}).items()})
                total_wins = _cache.get("total_wins", 0)

            # Processa apenas novos trades (incremental)
            for t in trades[start_idx:]:
                ativo  = t.get("ativo",    "?")
                result = t.get("result",   "?")
                hora   = t.get("hora",     "00:00:00")
                strat  = t.get("strategy", t.get("info", "?"))
                hh     = hora[:2] if hora else "00"
                try:
                    pnl = float(str(t.get("lucro", "0")).replace("+", "").replace("$", "").replace("R", "").strip())
                except (ValueError, TypeError):
                    pnl = 0.0
                # FIX SOROS-ANALYTICS: usa raw_profit para P&L real por ativo/hora/estratégia
                raw_pnl = t.get("raw_profit", pnl)
                is_win = result == "WIN"
                if is_win:
                    total_wins += 1
                for d, key in [(asset_stats, ativo), (hour_stats, hh), (strat_stats, strat)]:
                    d[key]["wins" if is_win else "losses"] += 1
                    d[key]["profit"] += raw_pnl

            # Salva cache atualizado
            self._analytics_cache = {
                "asset": {k: dict(v) for k, v in asset_stats.items()},
                "hour":  {k: dict(v) for k, v in hour_stats.items()},
                "strat": {k: dict(v) for k, v in strat_stats.items()},
                "total_wins": total_wins,
                "_processed_idx": current_size,
            }
            self._analytics_cache_size = current_size
            self._analytics_last_ms    = now_ms

            c = self.colors
            total = current_size
            wr_sess = total_wins / total * 100 if total > 0 else 0.0

            # ── Tabela de ativos ──────────────────────────────────────────────
            for item in self._an_asset_tree.get_children():
                self._an_asset_tree.delete(item)
            for ativo, s in sorted(asset_stats.items(),
                                   key=lambda x: x[1]["wins"] / max(1, x[1]["wins"] + x[1]["losses"]),
                                   reverse=True):
                t_total = s["wins"] + s["losses"]
                wr    = s["wins"] / t_total * 100 if t_total > 0 else 0.0
                pnl_s = f"+${s['profit']:.2f}" if s["profit"] >= 0 else f"-${abs(s['profit']):.2f}"
                tag   = "an_good" if wr >= 60 else "an_ok" if wr >= 50 else "an_bad"
                self._an_asset_tree.insert("", tk.END,
                    values=(ativo, t_total, s["wins"], s["losses"], f"{wr:.1f}%", pnl_s),
                    tags=(tag,))

            # ── Tabela por hora ───────────────────────────────────────────────
            for item in self._an_hour_tree.get_children():
                self._an_hour_tree.delete(item)
            for hh in sorted(hour_stats.keys()):
                s     = hour_stats[hh]
                t_total = s["wins"] + s["losses"]
                wr    = s["wins"] / t_total * 100 if t_total > 0 else 0.0
                pnl_s = f"+${s['profit']:.2f}" if s["profit"] >= 0 else f"-${abs(s['profit']):.2f}"
                tag   = "an_good" if wr >= 60 else "an_ok" if wr >= 50 else "an_bad"
                self._an_hour_tree.insert("", tk.END,
                    values=(f"{hh}h", t_total, f"{wr:.1f}%", pnl_s), tags=(tag,))

            # ── Tabela por estratégia ─────────────────────────────────────────
            if hasattr(self, "_an_strat_tree"):
                for item in self._an_strat_tree.get_children():
                    self._an_strat_tree.delete(item)
                for strat, s in sorted(strat_stats.items(),
                                       key=lambda x: x[1]["wins"] / max(1, x[1]["wins"] + x[1]["losses"]),
                                       reverse=True):
                    t_total = s["wins"] + s["losses"]
                    wr    = s["wins"] / t_total * 100 if t_total > 0 else 0.0
                    pnl_s = f"+${s['profit']:.2f}" if s["profit"] >= 0 else f"-${abs(s['profit']):.2f}"
                    tag   = "an_good" if wr >= 60 else "an_ok" if wr >= 50 else "an_bad"
                    strat_name = str(strat)[:28] if strat else "?"
                    self._an_strat_tree.insert("", tk.END,
                        values=(strat_name, t_total, f"{wr:.1f}%", pnl_s), tags=(tag,))

            # ── Insights enriquecidos ─────────────────────────────────────────
            w = self._an_insights_text
            w.configure(state="normal")
            w.delete("1.0", tk.END)
            w.insert(tk.END, "💡 Insights da Sessão\n", "title")

            if wr_sess >= 65:
                w.insert(tk.END, f"🔥 Win rate excepcional: {wr_sess:.1f}%\n", "good")
            elif wr_sess >= 55:
                w.insert(tk.END, f"✅ Sessão positiva: {wr_sess:.1f}%\n", "good")
            elif wr_sess >= 45:
                w.insert(tk.END, f"⚠️ Win rate marginal: {wr_sess:.1f}% — monitore.\n", "warn")
            else:
                w.insert(tk.END, f"🛑 Win rate baixo: {wr_sess:.1f}% — considere pausar.\n", "bad")

            if asset_stats:
                best_a  = max(asset_stats.items(),
                              key=lambda x: x[1]["wins"] / max(1, x[1]["wins"] + x[1]["losses"]))
                worst_a = min(asset_stats.items(),
                              key=lambda x: x[1]["wins"] / max(1, x[1]["wins"] + x[1]["losses"]))
                bwr = best_a[1]["wins"] / max(1, best_a[1]["wins"] + best_a[1]["losses"]) * 100
                wwr = worst_a[1]["wins"] / max(1, worst_a[1]["wins"] + worst_a[1]["losses"]) * 100
                w.insert(tk.END, f"🏅 Melhor ativo: {best_a[0]} ({bwr:.0f}% WR) — priorize!\n", "good")
                if worst_a[0] != best_a[0] and wwr < 50:
                    w.insert(tk.END, f"⛔ Evitar: {worst_a[0]} ({wwr:.0f}% WR)\n", "bad")

            if hour_stats:
                best_h = max(hour_stats.items(),
                             key=lambda x: x[1]["wins"] / max(1, x[1]["wins"] + x[1]["losses"]))
                bh_wr  = best_h[1]["wins"] / max(1, best_h[1]["wins"] + best_h[1]["losses"]) * 100
                w.insert(tk.END, f"⏰ Melhor horário: {best_h[0]}h ({bh_wr:.0f}% WR)\n", "good")

            w.configure(state="disabled")

        except Exception:
            pass

    def _set_log_filter(self, level):
        """Define o filtro de nível do log e atualiza visual dos botões."""
        try:
            self._log_filter_level.set(level)
            for lvl, btn in self._log_level_btns.items():
                if lvl == level:
                    btn.config(bg="#3a3a60")
                else:
                    btn.config(bg="#1a1a2a")
        except Exception:
            pass

    def _on_log_search_change(self, *_):
        """BUG-UI-3 FIX: debounce de 300ms para evitar busca a cada keystroke.
        widget.search() percorre todo o Text widget (O(n)) — sem debounce
        congela a UI ao digitar com log grande."""
        if hasattr(self, "_log_search_debounce_id"):
            try:
                self.root.after_cancel(self._log_search_debounce_id)
            except Exception:
                pass
        self._log_search_debounce_id = self.root.after(300, self._apply_log_search)

    def _apply_log_search(self):
        """Busca inline no log (highlight simples)."""
        try:
            term = self._log_search_var.get().strip()
            widget = self.txt_log
            widget.tag_remove("search_hl", "1.0", tk.END)
            if not term:
                return
            widget.tag_config("search_hl", background="#5a4a00", foreground="white")
            start = "1.0"
            while True:
                pos = widget.search(term, start, stopindex=tk.END, nocase=True)
                if not pos:
                    break
                end = f"{pos}+{len(term)}c"
                widget.tag_add("search_hl", pos, end)
                start = end
        except Exception:
            pass

    def _copy_selected_log(self, event=None):
        return self._copy_logs_to_clipboard(False)

    def _select_all_log(self, event=None):
        try:
            self.txt_log.tag_add("sel", "1.0", tk.END)
            self.txt_log.mark_set("insert", tk.END)
            self.txt_log.see("insert")
        except Exception:
            pass
        return "break"

    def _on_log_key(self, event):
        """Mantém o log somente leitura sem bloquear Ctrl+C/Ctrl+A."""
        try:
            ctrl = bool(event.state & 0x0004)
            key = (event.keysym or "").lower()
            if ctrl and key == "c":
                return self._copy_selected_log(event)
            if ctrl and key == "a":
                return self._select_all_log(event)
            if key in ("left", "right", "up", "down", "prior", "next", "home", "end"):
                return None
        except Exception:
            pass
        return "break"

    def _copy_logs_to_clipboard(self, all_text=False):
        """Copia seleção ou todo o conteúdo visível da aba Logs."""
        try:
            if all_text:
                history = getattr(self, "_log_history", None)
                if history:
                    text = "".join(history).strip()
                else:
                    text = self.txt_log.get("1.0", tk.END).strip()
            else:
                try:
                    text = self.txt_log.get("sel.first", "sel.last")
                except Exception:
                    text = self.txt_log.get("1.0", tk.END).strip()
            if not text:
                return "break"
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
        except Exception:
            pass
        return "break"

    def _clear_logs(self):
        """Limpa o widget de log."""
        try:
            # FIX UI-SPEED: widget ja esta em state=normal permanente
            self.txt_log.delete("1.0", tk.END)
            self._log_buffer.clear()
            self._log_history.clear()
            self._log_line_count = 0
            if hasattr(self, "_log_count_lbl"):
                self._log_count_lbl.config(text="0 linhas")
        except Exception:
            pass

    # =========================================================================
    # LOG
    # =========================================================================

    def _append_log(self, msg: str, level: str = "INFO"):
        """Adiciona ao buffer. Flush sempre via timer — nunca síncrono."""
        if level == "DEBUG":
            return
        ts   = datetime.now().strftime("%H:%M:%S")
        line = (f"[{ts}] {msg}\n", level)
        self._log_buffer.append(line)
        self._log_history.append(line[0])
        archive_max = int(getattr(self, "_log_archive_max_lines", 100000) or 100000)
        if len(self._log_history) > archive_max:
            del self._log_history[:max(1, len(self._log_history) - archive_max)]
        # Descarta linhas antigas se o buffer crescer demais (UI muito lenta)
        buffer_max = int(getattr(self, "_log_buffer_max_lines", 20000) or 20000)
        if len(self._log_buffer) > buffer_max:
            keep = int(getattr(self, "_log_buffer_keep_lines", 18000) or 18000)
            self._log_buffer = self._log_buffer[-keep:]

    def _flush_log_buffer(self):
        """Escreve buffer no widget em uma única operação. Verifica scroll position."""
        # FREEZE FIX: quando minimizado, não renderiza no widget — mantém só o buffer
        if getattr(self, "_window_minimized", False):
            return
        if not self._log_buffer:
            return
        try:
            # Flush em lotes moderados: mantém a UI leve, mas evita atraso/perda de histórico.
            flush_batch = int(getattr(self, "_log_flush_batch", 20) or 20)
            buf = list(self._log_buffer[:flush_batch])
            del self._log_buffer[:flush_batch]
            widget = self.txt_log
            # FIX UI-SPEED: configure(state) removido -- widget permanece em state=normal

            level_filter = getattr(self, "_log_filter_level", None)
            flt = level_filter.get() if level_filter else "TODOS"

            try:
                at_end = widget.yview()[1] >= 0.95
            except Exception:
                at_end = True

            _lines_written = 0
            for text, tag in buf:
                if flt != "TODOS" and tag != flt:
                    continue
                widget.insert(tk.END, text, tag)
                if "\n" in text:
                    _lines_written += 1

            autoscroll = getattr(self, "_log_autoscroll", None)
            do_scroll = autoscroll.get() if autoscroll else True
            if at_end and do_scroll:
                widget.see(tk.END)

            self._log_line_count = getattr(self, "_log_line_count", 0) + _lines_written
            self._log_flush_count = getattr(self, "_log_flush_count", 0) + 1
            widget_max = int(getattr(self, "_log_widget_max_lines", 10000) or 10000)
            trim_batch = int(getattr(self, "_log_trim_batch", 250) or 250)
            if self._log_line_count > widget_max:
                try:
                    widget.delete("1.0", f"{trim_batch + 1}.0")
                    self._log_line_count = max(0, self._log_line_count - trim_batch)
                except Exception:
                    pass
            if hasattr(self, "_log_count_lbl"):
                self._log_count_lbl.config(text=f"{self._log_line_count} linhas")

            # FIX UI-SPEED: configure(state=disabled) removido -- sem custo de state-change
        except Exception:
            pass

    def _log_flush_timer(self):
        """FIX UI-SPEED: flush gerenciado pelo _render_pass_timer. No-op agora."""
        pass

    def _render_pass_timer(self):
        """Render pass separado: executa redraws Tk agrupados a cada 250ms.
        FIX UI-SPEED: desacopla atualizacao de dados (poll, 120ms) do redesenho
        Tk (render, 250ms). Durante transicoes de aba ou arrasto de janela,
        o OS precisa de frames livres -- este timer garante janelas de ~130ms
        sem nenhuma operacao Tk pesada."""
        if not getattr(self, "_window_minimized", False):
            try:
                # Flush de log (operacao mais cara por causa do Text widget)
                self._flush_log_buffer()
            except Exception:
                pass
            try:
                # Dashboard update pendente (so se houve mudanca de dados)
                if getattr(self, "_render_dash_pending", False):
                    self._render_dash_pending = False
                    self._do_dashboard_update()
            except Exception:
                pass
        # Adapta intervalo: usuario ativo = 300ms, inativo = 250ms
        _user_recent = (time.monotonic() - getattr(self, "_last_user_event_ts", 0)) < 0.15
        interval = 300 if _user_recent else 250
        self.root.after(interval, self._render_pass_timer)

    # =========================================================================
    # STATUS BAR
    # =========================================================================

    def _set_status(self, msg: str):
        try:
            self.lbl_status.config(text=msg)
        except Exception:
            pass

    # =========================================================================
    # UI KEEPALIVE (evita freeze do Tkinter durante polling)
    # =========================================================================

    def _start_keepalive(self):
        # PERF-08: keepalive removido — o loop root.after() do poll já mantém
        # o event loop ativo. Um timer extra só adicionava wake-ups desnecessários.
        pass

    def _stop_keepalive(self):
        pass

    def _do_keepalive(self):
        pass

    # =========================================================================
    # TOGGLE DE INPUTS
    # =========================================================================

    def toggle_inputs(self, state: str):
        # Entries e Combos
        for w in self.input_widgets:
            try:
                if isinstance(w, ttk.Combobox):
                    w.configure(state="readonly" if state == "normal" else "disabled")
                else:
                    w.configure(state=state)
            except Exception:
                pass
        # Checkbuttons — travados durante operação
        for w in self.lockable_widgets:
            try:
                w.configure(state=state)
            except Exception:
                pass
        # Listbox de confluências
        try:
            self.lst_confluence.configure(state=state)
        except Exception:
            pass

    @staticmethod
    def _btn_state(btn, state: str):
        try:
            btn.config(state=state)
        except Exception:
            try:
                btn.configure(state=state)
            except Exception:
                pass

    # =========================================================================
    # COLETA DE CONFIG DA UI
    # =========================================================================

    def _collect_full_config(self) -> dict:
        selected_indices   = self.lst_confluence.curselection()
        selected_confluences = [self.lst_confluence.get(i) for i in selected_indices]
        try:
            delay_val = float(self.entry_delay.get().strip())
        except Exception:
            delay_val = 0.0

        return {
            "email":                 self.entry_email.get().strip(),
            "password":              self.entry_pass.get(),
            "account_type":          self.combo_account.get(),
            "broker":                getattr(self, "combo_broker", None) and self.combo_broker.get() or "IQ Option",
            "amount":                self.entry_amount.get(),
            "amount_pct":            self.amount_pct.get(),
            "timeframe":             self.combo_timeframe.get(),
            "strategy":              self.combo_strategy.get(),
            "stop_win":              self.entry_stop_win.get(),
            "stop_win_pct":          self.stop_win_pct.get(),
            "stop_loss":             self.entry_stop_loss.get(),
            "stop_loss_pct":         self.stop_loss_pct.get(),
            "use_adaptive_stop_win": self.use_adaptive_stop_win.get(),
            "adaptive_sw_tiers":     [
                {"min_ops": e[0].get(), "wr_below": e[1].get(), "new_sw": e[2].get()}
                for e in getattr(self, "_adpsw_tier_entries", [])
                if e[1].get().strip() and e[2].get().strip()
            ],
            "min_payout":            self.entry_min_payout.get(),
            "management":            _sanitize_management_name(self.combo_management.get()),
            "martingale_factor":     self.entry_martingale_factor.get(),
            "martingale_levels":     self.entry_martingale_levels.get(),
            "mao_fixa_ops_limit":    self.entry_mao_fixa_ops.get() if hasattr(self, "entry_mao_fixa_ops") else "0",
            "soros_levels":          self.entry_soros_levels.get(),
            "hybrid_ai_blocks":              self.entry_hia_blocks.get()          if hasattr(self, "entry_hia_blocks")          else "3",
            "hybrid_ai_use_ai":              self.use_hia_ai.get()                if hasattr(self, "use_hia_ai")                else True,
            "hybrid_ai_tier1_min_prob":      self.entry_hia_tier1_prob.get()      if hasattr(self, "entry_hia_tier1_prob")      else "60",
            "hybrid_ai_tier1_factor":        self.entry_hia_tier1_factor.get()    if hasattr(self, "entry_hia_tier1_factor")    else "1.2",
            "hybrid_ai_tier2_min_prob":      self.entry_hia_tier2_prob.get()      if hasattr(self, "entry_hia_tier2_prob")      else "75",
            "hybrid_ai_tier2_factor":        self.entry_hia_tier2_factor.get()    if hasattr(self, "entry_hia_tier2_factor")    else "1.5",
            "hybrid_ai_tier3_min_prob":      self.entry_hia_tier3_prob.get()      if hasattr(self, "entry_hia_tier3_prob")      else "90",
            "hybrid_ai_soros_min_winrate":   self.entry_hia_soros_wr.get()        if hasattr(self, "entry_hia_soros_wr")        else "60",
            "hybrid_ai_tighten_at_pct":      self.entry_hia_tighten_pct.get()     if hasattr(self, "entry_hia_tighten_pct")     else "70",
            "hybrid_ai_tighten_factor":      self.entry_hia_tighten_factor.get()  if hasattr(self, "entry_hia_tighten_factor")  else "0.5",
            "hybrid_ai_max_consec_losses":   self.entry_hia_max_losses.get()      if hasattr(self, "entry_hia_max_losses")      else "4",
            "hybrid_ai_pause_on_max_losses": self.use_hia_pause_on_max_losses.get() if hasattr(self, "use_hia_pause_on_max_losses") else True,
            "hybrid_ai_lock_enabled":        self.use_hia_lock.get()              if hasattr(self, "use_hia_lock")              else False,
            "hybrid_ai_lock_pct":            self.entry_hia_lock_pct.get()        if hasattr(self, "entry_hia_lock_pct")        else "50",
            "fx2_limit_wins":        self.entry_fx2_limit_wins.get()   if hasattr(self, "entry_fx2_limit_wins")   else "4",
            "fx2_limit_losses":      self.entry_fx2_limit_losses.get() if hasattr(self, "entry_fx2_limit_losses") else "2",
            "entry_delay":           delay_val,
            "confluences_list":      selected_confluences,
            "confluence_period":     self.entry_conf_period.get(),
            "confluence_configs":    {k: w.get() for k, w in self._conf_cfg_widgets.items()},
            "debug_mode":            self.debug_mode.get(),
            "use_cataloger":         self.use_cataloger.get(),
            "use_best_signal_selection": self.use_best_signal_selection.get(),
            "use_strategy_switch":   self.use_strategy_switch.get(),
            "strategy_switch_b":     getattr(self, "combo_sw_strat_b", None) and self.combo_sw_strat_b.get() or "",
            "strategy_switch_ops":   getattr(self, "entry_sw_ops", None) and self.entry_sw_ops.get() or "5",
            "strategy_switch_wr":    getattr(self, "entry_sw_wr",  None) and self.entry_sw_wr.get()  or "50",
            "sw_b_confluences_list":  [self.lst_sw_b_confluence.get(i)
                                        for i in self.lst_sw_b_confluence.curselection()]
                                       if hasattr(self, "lst_sw_b_confluence") else [],
            "sw_b_use_trend_filter":   self.sw_b_use_trend_filter.get()    if hasattr(self, "sw_b_use_trend_filter")    else False,
            "sw_b_use_doji_filter":    self.sw_b_use_doji_filter.get()     if hasattr(self, "sw_b_use_doji_filter")     else False,
            "sw_b_use_rate_filter":    False,
            "sw_b_use_balance_filter": self.sw_b_use_balance_filter.get()  if hasattr(self, "sw_b_use_balance_filter")  else False,
            "sw_b_use_spike_filter":   self.sw_b_use_spike_filter.get()    if hasattr(self, "sw_b_use_spike_filter")    else False,
            "use_rate_filter":       False,
            "use_trend_filter":      self.use_trend_filter.get(),
            "use_strong_trend_filter": self.use_strong_trend_filter.get(),
            "strong_trend_adx_min":  getattr(self, "entry_strong_trend_adx", None) and self.entry_strong_trend_adx.get() or "22",
            "market_type":           self.combo_market_type.get(),
            "use_asset_limiter":     getattr(self, "var_asset_limiter", None) and self.var_asset_limiter.get() or False,
            "asset_limit":           getattr(self, "entry_asset_limit", None) and self.entry_asset_limit.get() or "10",
            "use_top_assets_filter": getattr(self, "var_top_assets_auto", None) and self.var_top_assets_auto.get() or False,
            "top_assets_after_ops":  getattr(self, "entry_top_assets_after_ops", None) and self.entry_top_assets_after_ops.get() or "30",
            "top_assets_min_wr":     getattr(self, "entry_top_assets_min_wr", None) and self.entry_top_assets_min_wr.get() or "70",
            "top_assets_min_assets": getattr(self, "entry_top_assets_min_assets", None) and self.entry_top_assets_min_assets.get() or "20",
            "use_asset_ban":         getattr(self, "var_asset_ban", None) and self.var_asset_ban.get() or False,
            "ban_losses":            getattr(self, "entry_ban_losses", None) and self.entry_ban_losses.get() or "3",
            "ban_duration":          getattr(self, "combo_ban_duration", None) and self.combo_ban_duration.get() or "15 min",
            # Whitelist de ativos: o engine só opera os ativos casados com esta lista.
            "use_asset_whitelist":   getattr(self, "var_asset_whitelist", None) and self.var_asset_whitelist.get() or False,
            "asset_whitelist_str":   self._whitelist_get_text() if hasattr(self, "txt_asset_whitelist") else "",
            "asset_whitelist":       self._parse_asset_whitelist(self._whitelist_get_text()) if hasattr(self, "txt_asset_whitelist") else [],
            # Blacklist de ativos: o engine nunca opera os ativos casados com esta lista.
            "use_asset_blacklist":   getattr(self, "var_asset_blacklist", None) and self.var_asset_blacklist.get() or False,
            "asset_blacklist_str":   self._blacklist_get_text() if hasattr(self, "txt_asset_blacklist") else "",
            "asset_blacklist":       self._parse_asset_whitelist(self._blacklist_get_text()) if hasattr(self, "txt_asset_blacklist") else [],
            "use_pre_backtest":      self.use_pre_backtest.get(),
            "use_realtime_payout":   self.use_realtime_payout.get(),
            "use_atomic_clock":      self.use_atomic_clock.get(),
            "use_market_thermometer":self.use_market_thermometer.get(),
            "use_doji_filter":       self.use_doji_filter.get(),
            "use_candle_balance_filter": self.use_candle_balance_filter.get(),
            "use_spike_filter":      self.use_spike_filter.get(),
            "spike_filter_mult":     getattr(self, "entry_spike_mult", None) and self.entry_spike_mult.get() or "3.0",
            # Filtro de Qualidade de Ativo
            "use_quality_filter":       self.use_quality_filter.get()       if hasattr(self, "use_quality_filter")       else True,
            "qf_block_synthetic":       self.qf_block_synthetic.get()       if hasattr(self, "qf_block_synthetic")       else True,
            "qf_block_exotic_fx":       self.qf_block_exotic_fx.get()       if hasattr(self, "qf_block_exotic_fx")       else True,
            "qf_block_meme_crypto":     self.qf_block_meme_crypto.get()     if hasattr(self, "qf_block_meme_crypto")     else True,
            "qf_block_us_stocks_hours": self.qf_block_us_stocks_hours.get() if hasattr(self, "qf_block_us_stocks_hours") else True,
            "use_living_brain":      getattr(self, "use_living_brain", None) and self.use_living_brain.get() or False,
            "living_brain_block_risk": getattr(self, "entry_living_brain_block_risk", None) and self.entry_living_brain_block_risk.get() or "78",
            "living_brain_warn_risk": getattr(self, "entry_living_brain_warn_risk", None) and self.entry_living_brain_warn_risk.get() or "62",
            "living_brain_min_ops":  getattr(self, "entry_living_brain_min_ops", None) and self.entry_living_brain_min_ops.get() or "3",
            "living_brain_horizon_h": getattr(self, "entry_living_brain_horizon", None) and self.entry_living_brain_horizon.get() or "24",
            "living_brain_shadow_enabled": getattr(self, "use_living_brain_shadow", None) and self.use_living_brain_shadow.get() or False,
            "living_brain_regime_enabled": getattr(self, "use_living_brain_regime", None) and self.use_living_brain_regime.get() or False,
            "living_brain_masa_pressure": getattr(self, "use_living_brain_masa_pressure", None) and self.use_living_brain_masa_pressure.get() or False,
            "living_brain_pattern_pause_min": getattr(self, "entry_living_brain_pattern_pause", None) and self.entry_living_brain_pattern_pause.get() or "10",
            "use_otc_ico":           self.use_otc_ico.get(),
            "filtrar_desvio_preco":  self.filtrar_desvio_preco.get(),
            "desvio_preco_zscore_max": getattr(self, "entry_desvio_zscore", None) and self.entry_desvio_zscore.get() or "3.0",
            "desvio_preco_janela":     getattr(self, "entry_desvio_janela", None) and self.entry_desvio_janela.get() or "50",
            "ico_threshold":         getattr(self, "entry_ico_threshold", None) and self.entry_ico_threshold.get() or "0.62",
            # ── Validação por IA externa (LLM) — gate final ────────────────────
            # "ai_providers": cadeia de fallback (Groq → Gemini → Z.ai, cada um
            # opcional). Os campos ai_provider/ai_model/ai_api_key legados
            # continuam preenchidos (espelhando o 1º item da cadeia) só pra
            # compatibilidade com configs/telemetria antigas — quem manda de
            # verdade é a lista.
            "use_ai_validation":  self.use_ai_validation.get(),
            "ai_providers":       self._build_ai_providers_chain(),
            "ai_provider":        self._ai_providers_chain_legacy_field("provider", "groq"),
            "ai_model":           self._ai_providers_chain_legacy_field("model", "openai/gpt-oss-20b"),
            "ai_api_key":         self._ai_providers_chain_legacy_field("api_key", ""),
            "ai_gemini_api_key":  getattr(self, "entry_ai_gemini_api_key", None) and self.entry_ai_gemini_api_key.get().strip() or "",
            "ai_api_key_2":        getattr(self, "entry_ai_api_key_2", None) and self.entry_ai_api_key_2.get().strip() or "",
            "ai_gemini_api_key_2": getattr(self, "entry_ai_gemini_api_key_2", None) and self.entry_ai_gemini_api_key_2.get().strip() or "",
            "ai_zai_api_key_2":    getattr(self, "entry_ai_zai_api_key_2", None) and self.entry_ai_zai_api_key_2.get().strip() or "",
            "ai_zai_model":       getattr(self, "combo_ai_zai_model", None) and self.combo_ai_zai_model.get() or "glm-4.5-flash",
            "ai_zai_api_key":     getattr(self, "entry_ai_zai_api_key", None) and self.entry_ai_zai_api_key.get().strip() or "",
            "ai_min_confidence":  getattr(self, "entry_ai_min_confidence", None) and self.entry_ai_min_confidence.get() or "50",
            "ai_timeout":         getattr(self, "entry_ai_timeout", None) and self.entry_ai_timeout.get() or "4.0",
            "ai_fail_open":       self.ai_fail_open.get(),
            # ── ICO IA 2.0 ──────────────────────────────────────────────────────
            "use_ico_ai":               self.use_ico_ai.get(),
            "ico_ai_block_bait":        self.ico_ai_block_bait.get(),
            "ico_ai_block_hostile_wick": self.ico_ai_block_hostile.get(),
            "ico_ai_block_weak_close":  self.ico_ai_block_weak_close.get(),
            "ico_ai_use_memory":        self.ico_ai_use_memory.get(),
            "ico_ai_thr_high_stake":    getattr(self, "entry_ico_ai_thr_high", None) and self.entry_ico_ai_thr_high.get() or "0.75",
            "ico_ai_max_trap_risk":     getattr(self, "entry_ico_ai_max_trap", None)  and self.entry_ico_ai_max_trap.get()  or "60",
            "ico_ai_min_trust":         getattr(self, "entry_ico_ai_min_trust", None) and self.entry_ico_ai_min_trust.get() or "45",
            "doji_max":              self.entry_doji_max.get(),
            "session_duration":      self.entry_duration.get(),
            "stop_only_profit":      self.stop_only_profit.get(),
            "use_news_filter":       self.use_news_filter.get(),
            "use_global_loss_pause": getattr(self, "var_global_loss_pause", None) and self.var_global_loss_pause.get() or False,
            "global_loss_pause_streak": getattr(self, "entry_global_loss_pause_streak", None) and self.entry_global_loss_pause_streak.get() or "3",
            "global_loss_pause_minutes": getattr(self, "entry_global_loss_pause_minutes", None) and self.entry_global_loss_pause_minutes.get() or "20",
            "ttz_block_red":         self.ttz_block_red.get(),
            "ttz_block_orange":      self.ttz_block_orange.get(),
            "ttz_block_yellow":      self.ttz_block_yellow.get(),
            "ttz_block_green":       self.ttz_block_green.get(),
            "use_recovery_cycles":   self.use_recovery_cycles.get(),
            "recovery_cycles_count": getattr(self, "entry_recovery_cycles", None) and self.entry_recovery_cycles.get() or "2",
            "use_adaptive_martingale": self.use_adaptive_martingale.get(),
            "use_mart_recovery":       getattr(self, "use_mart_recovery",   None) and self.use_mart_recovery.get()   or False,
            "mart_recovery_from_gale": getattr(self, "entry_mart_rec_from", None) and self.entry_mart_rec_from.get() or "2",
            "masaniello_wins":       self.entry_masa_wins.get(),
            "masaniello_total":      self.entry_masa_total.get(),
            "masaniello_capital":    self.entry_masa_capital.get(),
            "masaniello_payout":     self.entry_masa_payout.get(),
            # FIX BUG14: chave "payout" nunca era enviada ao engine.
            # Martingale, SorosRec e fallbacks liam cfg.get("payout") e recebiam
            # None → fallbackavam para 80% ou 85% hardcoded, ignorando o payout real.
            # Agora: "payout" = masaniello_payout (campo compartilhado do painel de banca).
            "payout":                self.entry_masa_payout.get(),
            # sorosrec_payout também ficava sempre em 80% (nunca configurado).
            "sorosrec_payout":       self.entry_masa_payout.get(),
            "masaniello_protection": self.combo_masa_protection.get(),
            "masaniello_guard_enabled": getattr(self, "var_masa_guard", None) and self.var_masa_guard.get() or False,
            "masaniello_guard_loss_streak": getattr(self, "entry_masa_guard_losses", None) and self.entry_masa_guard_losses.get() or "4",
            "masaniello_guard_top_n": getattr(self, "entry_masa_guard_top_n", None) and self.entry_masa_guard_top_n.get() or "2",
            "masaniello_guard_min_ops": getattr(self, "entry_masa_guard_min_ops", None) and self.entry_masa_guard_min_ops.get() or "2",
            "masaniello_guard_bt_candles": getattr(self, "entry_masa_guard_bt_candles", None) and self.entry_masa_guard_bt_candles.get() or "100",
            "masaniello_guard_anti_loop_min": getattr(self, "entry_masa_guard_anti_loop", None) and self.entry_masa_guard_anti_loop.get() or "5",
            "masaniello_guard_expand_top_n": getattr(self, "entry_masa_guard_expand_top", None) and self.entry_masa_guard_expand_top.get() or "5",
            "masaniello_guard_pause_min": getattr(self, "entry_masa_guard_pause", None) and self.entry_masa_guard_pause.get() or "10",
            # FIX: 'BoolVar.get() or True' → False or True = True → nunca desligável
            "prometheus_instant_gale":  getattr(self, "prometheus_instant_gale", None) and self.prometheus_instant_gale.get() or False,
            # ── HYDRA PREDADOR ────────────────────────────────────────────────────
            "hp_batedor_amount":   getattr(self, "entry_hp_batedor",  None) and self.entry_hp_batedor.get()  or "2.0",
            "hp_predador_amount":  getattr(self, "entry_hp_predador", None) and self.entry_hp_predador.get() or "10.0",
            "hp_min_score_batedor":  getattr(self, "entry_hp_s3", None) and self.entry_hp_s3.get() or "3.0",
            "hp_min_score_predador": getattr(self, "entry_hp_s4", None) and self.entry_hp_s4.get() or "5.0",
            # FIX: mesmo bug — BoolVar False or True = True
            "hp_require_trend":    self.hp_require_trend.get() if hasattr(self, "hp_require_trend") else True,
            "hp_max_soros_mult":   getattr(self, "entry_hp_max_soros", None) and self.entry_hp_max_soros.get() or "3.0",
            # ── FÊNIX ───────────────────────────────────────────
            "fenix_attack":        getattr(self, "entry_fenix_attack", None) and self.entry_fenix_attack.get() or "15.00",
            "fenix_recovery_amounts": ",".join(
                f"{v:.2f}" for v in self._fenix_calc_seq(
                    float(getattr(self, "entry_fenix_attack", None) and self.entry_fenix_attack.get() or 15.0),
                    float(self.entry_payout.get()) / 100.0 if hasattr(self, "entry_payout") else 0.85
                )
            ) if hasattr(self, "entry_fenix_attack") else "6.50,9.00,13.00,18.00,26.00,37.00",
            # ── REGENESIS TOP ────────────────────────────────────
            "regenesis_recovery_pct": getattr(self, "entry_regenesis_recovery_pct", None) and self.entry_regenesis_recovery_pct.get() or "100",
            "regenesis_test_stake":   getattr(self, "entry_regenesis_test_stake", None) and self.entry_regenesis_test_stake.get() or "2.00",
            "regenesis_test_ops":     getattr(self, "entry_regenesis_test_ops", None) and self.entry_regenesis_test_ops.get() or "10",
            "regenesis_start_after_losses": getattr(self, "entry_regenesis_start_losses", None) and self.entry_regenesis_start_losses.get() or "3",
            "regenesis_min_wr":       getattr(self, "entry_regenesis_min_wr", None) and self.entry_regenesis_min_wr.get() or "55",
            "regenesis_min_ops":      getattr(self, "entry_regenesis_min_ops", None) and self.entry_regenesis_min_ops.get() or "2",
            "regenesis_top_n":        getattr(self, "entry_regenesis_top_n", None) and self.entry_regenesis_top_n.get() or "4",
            "regenesis_caution_recovery_pct": getattr(self, "entry_regenesis_caution_pct", None) and self.entry_regenesis_caution_pct.get() or "50",
            "regenesis_caution_test_ops": getattr(self, "entry_regenesis_caution_ops", None) and self.entry_regenesis_caution_ops.get() or "10",
            "regenesis_max_stake_mult": getattr(self, "entry_regenesis_max_mult", None) and self.entry_regenesis_max_mult.get() or "5",
            # ── ORION VAULT TURBO ───────────────────────────────
            "orion_probe_stake": getattr(self, "entry_orion_probe_stake", None) and self.entry_orion_probe_stake.get() or "2.00",
            "orion_probe_ops": getattr(self, "entry_orion_probe_ops", None) and self.entry_orion_probe_ops.get() or "12",
            "orion_top_n": getattr(self, "entry_orion_top_n", None) and self.entry_orion_top_n.get() or "3",
            "orion_min_asset_ops": getattr(self, "entry_orion_min_asset_ops", None) and self.entry_orion_min_asset_ops.get() or "3",
            "orion_min_asset_wr": getattr(self, "entry_orion_min_asset_wr", None) and self.entry_orion_min_asset_wr.get() or "65",
            "orion_recovery_pct": getattr(self, "entry_orion_recovery_pct", None) and self.entry_orion_recovery_pct.get() or "30",
            "orion_turbo_recovery_pct": getattr(self, "entry_orion_turbo_recovery_pct", None) and self.entry_orion_turbo_recovery_pct.get() or "60",
            "orion_critical_debt_pct": getattr(self, "entry_orion_critical_debt_pct", None) and self.entry_orion_critical_debt_pct.get() or "45",
            "orion_max_stake_mult": getattr(self, "entry_orion_max_mult", None) and self.entry_orion_max_mult.get() or "6",
            "orion_max_burst_wins": getattr(self, "entry_orion_max_burst", None) and self.entry_orion_max_burst.get() or "2",
            "orion_freeze_ops": getattr(self, "entry_orion_freeze_ops", None) and self.entry_orion_freeze_ops.get() or "2",
            "orion_debt_probe_max": getattr(self, "entry_orion_debt_probe_max", None) and self.entry_orion_debt_probe_max.get() or "3",
            "orion_fallback_wr": getattr(self, "entry_orion_fallback_wr", None) and self.entry_orion_fallback_wr.get() or "50",
            "orion_hybrid_cycle_trades": getattr(self, "entry_orion_hybrid_cycle_trades", None) and self.entry_orion_hybrid_cycle_trades.get() or "6",
            "orion_hybrid_target_wins": getattr(self, "entry_orion_hybrid_target_wins", None) and self.entry_orion_hybrid_target_wins.get() or "4",
            "orion_hybrid_recovery_pct": getattr(self, "entry_orion_hybrid_recovery_pct", None) and self.entry_orion_hybrid_recovery_pct.get() or "30",
            "orion_hybrid_turbo_pct": getattr(self, "entry_orion_hybrid_turbo_pct", None) and self.entry_orion_hybrid_turbo_pct.get() or "50",
            "orion_hybrid_soros_steps": getattr(self, "entry_orion_hybrid_soros_steps", None) and self.entry_orion_hybrid_soros_steps.get() or "2",
            "orion_hybrid_soros_reinvest_pct": getattr(self, "entry_orion_hybrid_soros_reinvest_pct", None) and self.entry_orion_hybrid_soros_reinvest_pct.get() or "70",
            "orion_hybrid_micro_gales": getattr(self, "entry_orion_hybrid_micro_gales", None) and self.entry_orion_hybrid_micro_gales.get() or "1",
            "orion_hybrid_micro_gale_mult": getattr(self, "entry_orion_hybrid_micro_gale_mult", None) and self.entry_orion_hybrid_micro_gale_mult.get() or "1.45",
            "orion_hybrid_stop_buffer_pct": getattr(self, "entry_orion_hybrid_stop_buffer", None) and self.entry_orion_hybrid_stop_buffer.get() or "92",
            "orion_hybrid_busters_boost": getattr(self, "var_orion_hybrid_busters_boost", None) and self.var_orion_hybrid_busters_boost.get() or False,
            "use_session_duration":  self.use_session_duration.get(),
            "surf_flag_pattern":     self.surf_flag_pattern.get(),
            "surf_breakout_confirm": self.surf_breakout_confirm.get(),
            "surf_tweezer_bonus":    self.surf_tweezer_bonus.get(),
            "use_multi_timeframe":   self.use_multi_timeframe.get(),
            "use_remote_control":    self.use_remote_control.get(),
            "mute_system_alerts":    self.mute_system_alerts.get(),
            "send_entry_chart":      self.send_entry_chart.get(),
            "use_auto_ia":           self.use_auto_ia.get(),
            "use_ttz_autopause":     self.use_ttz_autopause.get(),
            "use_daily_report":      self.use_daily_report.get(),
            "daily_report_time":     self.daily_report_time.get(),
            "use_scheduler":         self.use_scheduler.get(),
            "scheduler_start_time":  self.scheduler_start_time.get(),
            "use_background_mode":   self.use_background_mode.get(),
            "close_on_stop_win":     self.close_on_stop_win.get(),
            "close_on_stop_loss":    self.close_on_stop_loss.get(),
            "stop_loss_lock_enabled": self.stop_loss_lock_enabled.get(),
            "use_pin_lock":          self.use_pin_lock.get(),
            "app_pin":               self.app_pin.get(),
            "theme":                 self.current_theme,
            # FIX UI-LITE: toggle de painéis em tempo real (default: desligado)
            "ui_panels_enabled":     bool(getattr(self, "ui_panels_enabled", None) and self.ui_panels_enabled.get()),
            # Credenciais Telegram (sempre passadas ao engine)
            "tg_token":              self.entry_tg_token.get().strip(),
            "tg_chat_id":            self.entry_tg_chat.get().strip(),
            # Ntfy.sh — notificações push
            "ntfy_topic":            getattr(self, "entry_ntfy_topic", None) and self.entry_ntfy_topic.get().strip() or "",
            # Parâmetros FIT
            "fit_ma_fast":           getattr(self, "entry_fit_fast",   None) and self.entry_fit_fast.get()   or "1",
            "fit_ma_slow":           getattr(self, "entry_fit_slow",   None) and self.entry_fit_slow.get()   or "34",
            "fit_signal":            getattr(self, "entry_fit_signal", None) and self.entry_fit_signal.get() or "5",
            # Parâmetros FIT V2
            "fit2_ma_fast":          getattr(self, "entry_fit2_fast",     None) and self.entry_fit2_fast.get()     or "1",
            "fit2_ma_slow":          getattr(self, "entry_fit2_slow",     None) and self.entry_fit2_slow.get()     or "34",
            "fit2_signal":           getattr(self, "entry_fit2_signal",   None) and self.entry_fit2_signal.get()   or "5",
            "fit2_trend":            getattr(self, "entry_fit2_trend",    None) and self.entry_fit2_trend.get()    or "100",
            "fit2_slope_bars":       getattr(self, "entry_fit2_slope",    None) and self.entry_fit2_slope.get()    or "5",
            "fit2_strength":         getattr(self, "entry_fit2_strength", None) and self.entry_fit2_strength.get() or "0.30",
            # Parâmetros SEAL
            "seal_ma_fast_period":          getattr(self, "entry_seal_fast",  None) and self.entry_seal_fast.get()  or "5",
            "seal_ma_slow_period":          getattr(self, "entry_seal_slow",  None) and self.entry_seal_slow.get()  or "8",
            "seal_ma_trend_period":         getattr(self, "entry_seal_trend", None) and self.entry_seal_trend.get() or "100",
            "seal_ma_avg":                  "2" if (getattr(self, "combo_seal_avg", None) and "EMA" in self.combo_seal_avg.get()) else "1",
            "seal_sync_resolution":         getattr(self, "entry_seal_sync",  None) and self.entry_seal_sync.get()  or "300",
            "seal_filter_resolution":       getattr(self, "entry_seal_filt",  None) and self.entry_seal_filt.get()  or "300",
            "seal_signal_period":           getattr(self, "entry_seal_sigp",  None) and self.entry_seal_sigp.get()  or "5",
            "seal_use_engulfing_ma_aligned":getattr(self, "seal_use_eng_ma",  None) and self.seal_use_eng_ma.get()  or False,
            "seal_use_macd_cross":          getattr(self, "seal_use_macd_x",  None) and self.seal_use_macd_x.get()  or False,
            "seal_use_macd_zero":           getattr(self, "seal_use_macd_z",  None) and self.seal_use_macd_z.get()  or False,
            "seal_use_histo_zero":          getattr(self, "seal_use_hist_z",  None) and self.seal_use_hist_z.get()  or False,
            # ── HYDRA OTC V2 — Anti-Manipulação ───────────────────────────────
            # FIX #1: usar _hv2_get/_hv2_bool em vez de `... and ... or default`,
            # que descartava valor "0" (avaliado como falsy) e voltava ao default.
            "hydra_v2_min_payout":             self._hv2_get("entry_hv2_min_payout", "85"),
            "hydra_v2_safety_margin":          self._hv2_get("entry_hv2_margin",     "7"),
            "hydra_v2_asset_max_loss_streak":  self._hv2_get("entry_hv2_maxloss",    "3"),
            "hydra_v2_quarantine_min":         self._hv2_get("entry_hv2_quar",       "20"),
            "hydra_v2_min_signals_eval":       self._hv2_get("entry_hv2_minsigs",    "10"),
            "hydra_v2_min_asset_wr_pct":       self._hv2_get("entry_hv2_minwr",      "0"),
            "hydra_v2_shadow_mode":            (getattr(self, "combo_hv2_shadow_mode", None).get()
                                                if getattr(self, "combo_hv2_shadow_mode", None) else "confirmativo"),
            "hydra_v2_block_lateral":          self._hv2_bool("var_hv2_block_lateral",   True),
            "hydra_v2_block_hostile":          self._hv2_bool("var_hv2_block_hostile",   True),
            "hydra_v2_use_shadow":             self._hv2_bool("var_hv2_use_shadow",      True),
            "hydra_v2_shadow_same_direction":  self._hv2_bool("var_hv2_shadow_same_dir", True),
            "hydra_v2_brain_enabled":          self._hv2_bool("var_hv2_brain_enabled", True),
            "hydra_v2_brain_max_risk":         self._hv2_get("entry_hv2_brain_max", "72"),
            "hydra_v2_brain_caution_risk":     self._hv2_get("entry_hv2_brain_caution", "55"),
            "hydra_v2_brain_caution_margin":   self._hv2_get("entry_hv2_brain_margin", "8"),
            "hydra_v2_bt_limiter_enabled":     self._hv2_bool("var_hv2_bt_limiter", False),
            "hydra_v2_bt_candles":             self._hv2_get("entry_hv2_bt_candles", "100"),
            "hydra_v2_bt_min_wr":              self._hv2_get("entry_hv2_bt_minwr", "60"),
            "hydra_v2_bt_min_ops":             self._hv2_get("entry_hv2_bt_minops", "3"),
            "hydra_v2_bt_dynamic_enabled":     self._hv2_bool("var_hv2_bt_dynamic", False),
            "hydra_v2_bt_rebalance_ops":       self._hv2_get("entry_hv2_bt_rebal_ops", "10"),
            "hydra_v2_bt_replace_worst":       self._hv2_get("entry_hv2_bt_replace", "3"),
            "hydra_v2_bt_dynamic_min_ops":     self._hv2_get("entry_hv2_bt_dyn_minops", "2"),
            "hydra_v2_global_guard_enabled":   self._hv2_bool("var_hv2_global_guard", True),
            "hydra_v2_global_loss_streak_pause": self._hv2_get("entry_hv2_guard_losses", "3"),
            "hydra_v2_global_wr_window":       self._hv2_get("entry_hv2_guard_window", "10"),
            "hydra_v2_global_min_wr":          self._hv2_get("entry_hv2_guard_wr", "45"),
            "hydra_v2_global_pause_min":       self._hv2_get("entry_hv2_guard_pause", "8"),
            "hydra_v2_ico_strict_personality": self._hv2_bool("var_hv2_ico_strict", True),
            "hydra_v2_vwlr_enabled":           self._hv2_bool("var_hv2_vwlr_enabled", True),
            "hydra_v2_vwlr_global_pause_enabled": self._hv2_bool("var_hv2_vwlr_enabled", True),
            "hydra_v2_vwlr_global_pause_min":  "5",
            # FIX #2: limite de ativos por scan
            "max_assets_per_scan":             self._hv2_get("entry_hv2_maxscan", "25"),
            # FIX #5: score mínimo absoluto quando Shadow está OFF
            "hydra_v2_min_score_no_shadow":    self._hv2_get("entry_hv2_minnoscore", "80"),
            # ── HYDRA OTC V3.1 — Guardian Anti-Armadilha ──────────────────────
            "hydra_v3_min_payout":               self._hv2_get("entry_hv3_min_payout",    "82"),
            "hydra_v3_min_score_gap":            self._hv2_get("entry_hv3_score_gap",     "12"),
            "hydra_v3_hostile_persona_min_score":self._hv2_get("entry_hv3_hostile_score", "80"),
            "hydra_v3_max_trap_risk":            self._hv2_get("entry_hv3_trap_risk",     "55"),
            "hydra_v3_caution_after_losses":     self._hv2_get("entry_hv3_caution_losses","2"),
            "hydra_v3_pause_losses_in_window":   self._hv2_get("entry_hv3_pause_losses",  "3"),
            "hydra_v3_caution_min_score":        self._hv2_get("entry_hv3_caution_score", "82"),
            "hydra_v3_pause_min_score":          self._hv2_get("entry_hv3_pause_score",   "95"),
            "hydra_v3_min_asset_wr":             self._hv2_get("entry_hv3_min_asset_wr",  "50"),
            "hydra_v3_block_neutral":            True,
            "hydra_v3_neutral_extreme_score":    "85",
            "hydra_v3_pause_window":             "5",
            # ── Algoritmo Genético ────────────────────────────────────────────
            # ── BUSTERS ──────────────────────────────────────────────
            "busters_f1_limit":   getattr(self, "entry_busters_f1_limit", None) and self.entry_busters_f1_limit.get() or "17.00",
            "busters_f3_recovery_pct": getattr(self, "entry_busters_f3_recovery_pct", None) and self.entry_busters_f3_recovery_pct.get() or "50",
            "busters_guard_enabled": getattr(self, "var_busters_guard_enabled", None) and self.var_busters_guard_enabled.get() or False,
            "busters_guard_loss_limit": getattr(self, "entry_busters_guard_loss_limit", None) and self.entry_busters_guard_loss_limit.get() or "2",
            "busters_guard_min_stake": getattr(self, "entry_busters_guard_min_stake", None) and self.entry_busters_guard_min_stake.get() or "2.00",
            "busters_guard_win_target": getattr(self, "entry_busters_guard_win_target", None) and self.entry_busters_guard_win_target.get() or "2",
            "busters_progressive_enabled": getattr(self, "var_busters_progressive", None) and self.var_busters_progressive.get() or False,
            "busters_progressive_mult": getattr(self, "entry_busters_progressive_mult", None) and self.entry_busters_progressive_mult.get() or "2.0",
            "busters_progressive_max_entries": getattr(self, "entry_busters_progressive_max", None) and self.entry_busters_progressive_max.get() or "4",
            "busters_auto_cycle": getattr(self, "var_busters_auto_cycle", None) and self.var_busters_auto_cycle.get() or False,
            "busters_same_asset": getattr(self, "var_busters_same_asset", None) and self.var_busters_same_asset.get() or False,
            "hydra_auto_cycle": getattr(self, "var_hydra_auto_cycle", None) and self.var_hydra_auto_cycle.get() or False,
            # ── BUSTERS 2.0 ───────────────────────────────────────────────────
            "b20_use_guardian":      getattr(self, "var_b20_guardian",  None) and self.var_b20_guardian.get()  or True,
            "b20_use_asset_memory":  getattr(self, "var_b20_mem",       None) and self.var_b20_mem.get()       or True,
            "b20_block_neutral_f2":  getattr(self, "var_b20_neutral",   None) and self.var_b20_neutral.get()   or True,
            "b20_f1_limit":          getattr(self, "entry_b20_f1_limit", None) and self.entry_b20_f1_limit.get() or "10.00",
            "b20_recovery_pct_f2":   getattr(self, "combo_b20_f2_pct",  None) and self.combo_b20_f2_pct.get()  or "70",
            "b20_f2_max_attempts":   getattr(self, "entry_b20_f2_att",  None) and self.entry_b20_f2_att.get()  or "2",
            "b20_score_min_f2":      getattr(self, "entry_b20_f2_score",None) and self.entry_b20_f2_score.get()or "80",
            "b20_trap_max_f2":       getattr(self, "entry_b20_f2_trap", None) and self.entry_b20_f2_trap.get() or "55",
            "b20_f2_pause_min":      getattr(self, "entry_b20_f2_pause",None) and self.entry_b20_f2_pause.get()or "5",
            "b20_trust_min_f2":      getattr(self, "entry_b20_trust_f2",None) and self.entry_b20_trust_f2.get()or "55",
            "b20_f3_debt_pct":       getattr(self, "entry_b20_f3_pct",  None) and self.entry_b20_f3_pct.get()  or "50",
            "b20_recovery_pct_f3":   getattr(self, "entry_b20_f3_rec",  None) and self.entry_b20_f3_rec.get()  or "50",
            "b20_score_min_f3":      getattr(self, "entry_b20_f3_score",None) and self.entry_b20_f3_score.get()or "90",
            "b20_trap_max_f3":       getattr(self, "entry_b20_f3_trap", None) and self.entry_b20_f3_trap.get() or "50",
            "b20_f3_max_fails":      getattr(self, "entry_b20_f3_fails",None) and self.entry_b20_f3_fails.get()or "2",
            "b20_f3_pause_min":      getattr(self, "entry_b20_f3_pause",None) and self.entry_b20_f3_pause.get()or "5",
            "b20_trust_min_f3":      getattr(self, "entry_b20_trust_f3",None) and self.entry_b20_trust_f3.get()or "60",
            "b20_f4_debt_pct":       getattr(self, "entry_b20_f4_pct",  None) and self.entry_b20_f4_pct.get()  or "70",
            "b20_f4_recovery_pct":   getattr(self, "entry_b20_f4_rec",  None) and self.entry_b20_f4_rec.get()  or "20",
            "b20_f4_stake":          getattr(self, "combo_b20_f4_stake",None) and self.combo_b20_f4_stake.get() or "base",
            "b20_score_min_f4":      getattr(self, "entry_b20_f4_score",None) and self.entry_b20_f4_score.get()or "95",
            "b20_trap_max_f4":       getattr(self, "entry_b20_f4_trap", None) and self.entry_b20_f4_trap.get() or "45",
            "b20_f4_pause_min":      getattr(self, "entry_b20_f4_pause",None) and self.entry_b20_f4_pause.get()or "10",
            "b20_f4_max_losses":     getattr(self, "entry_b20_f4_max",  None) and self.entry_b20_f4_max.get()  or "2",
            "b20_f4_back_f3_pct":    getattr(self, "entry_b20_f4_back_f3",None) and self.entry_b20_f4_back_f3.get() or "70",
            "b20_f4_back_f2_pct":    getattr(self, "entry_b20_f4_back_f2",None) and self.entry_b20_f4_back_f2.get() or "40",
            "b20_trust_min_f4":      getattr(self, "entry_b20_trust_f4",None) and self.entry_b20_trust_f4.get()or "65",
            "b20_trust_initial":     getattr(self, "entry_b20_trust_init",None) and self.entry_b20_trust_init.get() or "50",
            "b20_block_after_f2":    getattr(self, "entry_b20_blk_f2",  None) and self.entry_b20_blk_f2.get()  or "10",
            "b20_block_after_f3":    getattr(self, "entry_b20_blk_f3",  None) and self.entry_b20_blk_f3.get()  or "15",
            "b20_block_after_f4":    getattr(self, "entry_b20_blk_f4",  None) and self.entry_b20_blk_f4.get()  or "30",
            # ── OVERDRIVE SHADOW ──────────────────────────────────────────────
            "os_shadow_levels":        getattr(self, "entry_os_shadow_levels", None) and self.entry_os_shadow_levels.get() or "2",
            "os_overdrive_amount":     getattr(self, "entry_os_overdrive",     None) and self.entry_os_overdrive.get()     or "20.00",
            "os_gale_multipliers_str": getattr(self, "entry_os_multipliers",   None) and self.entry_os_multipliers.get()   or "1.25, 1.0",
            "os_gale_multipliers": (
                [float(x.strip()) for x in (getattr(self, "entry_os_multipliers", None)
                 and self.entry_os_multipliers.get() or "1.25, 1.0").split(",") if x.strip()]
            ),
            "os_use_adaptive": getattr(self, "use_os_adaptive", None) and self.use_os_adaptive.get() or False,
            "os_use_soros":    (self.use_os_soros.get() if hasattr(self, "use_os_soros") else True),
            "os_force_cycle":  (self.use_os_force_cycle.get() if hasattr(self, "use_os_force_cycle") else False),
            "titan_lento_losses":  getattr(self, "entry_titan_lento",  None) and self.entry_titan_lento.get()  or "3",
            "titan_critico_losses":getattr(self, "entry_titan_critico", None) and self.entry_titan_critico.get() or "5",
            "titan_turbo_wins":    getattr(self, "entry_titan_turbo",  None) and self.entry_titan_turbo.get()  or "2",
            "titan_timeout_min":   getattr(self, "entry_titan_timeout", None) and self.entry_titan_timeout.get() or "10",
            "titan_profit_lock":   self.var_titan_profit_lock.get() if hasattr(self, "var_titan_profit_lock") else True,
            "titan_lock_trig1":    getattr(self, "entry_titan_trig1", None) and self.entry_titan_trig1.get() or "50",
            "titan_lock_trig2":    getattr(self, "entry_titan_trig2", None) and self.entry_titan_trig2.get() or "75",
            "titan_lock_trig3":    getattr(self, "entry_titan_trig3", None) and self.entry_titan_trig3.get() or "100",
            "titan_lock_piso1":    getattr(self, "entry_titan_piso1", None) and self.entry_titan_piso1.get() or "25",
            "titan_lock_piso2":    getattr(self, "entry_titan_piso2", None) and self.entry_titan_piso2.get() or "50",
            "titan_lock_piso3":    getattr(self, "entry_titan_piso3", None) and self.entry_titan_piso3.get() or "70",
            # ── G.A.F. — Gerenciamento de Assimetria Fracionada ────────────────
            "gaf_perfil_risco":    getattr(self, "combo_gaf_perfil",     None) and self.combo_gaf_perfil.get()     or "Moderado",
            "gaf_unidade_base":    getattr(self, "entry_gaf_mao0",       None) and self.entry_gaf_mao0.get()       or "4.00",
            "gaf_mao1_valor":      getattr(self, "entry_gaf_mao1",       None) and self.entry_gaf_mao1.get()       or "5.72",
            "gaf_mao2_valor":      getattr(self, "entry_gaf_mao2",       None) and self.entry_gaf_mao2.get()       or "6.32",
            "gaf_mao3_valor":      getattr(self, "entry_gaf_mao3",       None) and self.entry_gaf_mao3.get()       or "10.63",
            "gaf_payout_minimo":   getattr(self, "entry_gaf_payout_min", None) and self.entry_gaf_payout_min.get() or "86",
            "gaf_stop_loss_diario":getattr(self, "entry_gaf_stop_loss",  None) and self.entry_gaf_stop_loss.get()  or "100.00",
            "gaf_mercy_rule_lucro":getattr(self, "entry_gaf_mercy",      None) and self.entry_gaf_mercy.get()      or "10.00",
            "gaf_resgate_ativacao":getattr(self, "entry_gaf_resgate",    None) and self.entry_gaf_resgate.get()    or "20.00",
            "gaf_bloco_tamanho":   getattr(self, "entry_gaf_bloco",      None) and self.entry_gaf_bloco.get()      or "5",
            "gaf_divida_recovery_enabled": (self.use_gaf_divida_recovery.get()
                                             if hasattr(self, "use_gaf_divida_recovery") else True),
            "gaf_divida_recovery_pct": getattr(self, "entry_gaf_divida_pct", None) and self.entry_gaf_divida_pct.get() or "30",
            # ── SALVATION — Gerenciamento Híbrido por Fases ─────────────────────
            "salvation_f1_boost_pct":    getattr(self, "entry_salv_f1_boost",       None) and self.entry_salv_f1_boost.get()       or "50",
            "salvation_f1_ceiling":      getattr(self, "entry_salv_f1_ceiling",     None) and self.entry_salv_f1_ceiling.get()     or "20.00",
            "salvation_f2_entry1_pct":   getattr(self, "entry_salv_f2_entry1_pct",  None) and self.entry_salv_f2_entry1_pct.get()  or "60",
            "salvation_f2_max_attempts": getattr(self, "entry_salv_f2_attempts",    None) and self.entry_salv_f2_attempts.get()    or "3",
            "salvation_f3_recovery_pct": getattr(self, "entry_salv_f3_pct",         None) and self.entry_salv_f3_pct.get()         or "50",
            "salvation_f4_recovery_pct": getattr(self, "entry_salv_f4_pct",         None) and self.entry_salv_f4_pct.get()         or "30",
            "salvation_f5_recovery_pct": getattr(self, "entry_salv_f5_pct",         None) and self.entry_salv_f5_pct.get()         or "50",
            "salvation_instant_reentry": (self.salvation_instant_reentry.get()
                                           if hasattr(self, "salvation_instant_reentry") else False),
            # ── Consenso Multi-Estratégia ─────────────────────────────────────
            "use_multi_consensus":     False,
            "consensus_min_votes":     getattr(self, "entry_consensus_min_votes", None) and self.entry_consensus_min_votes.get() or "2",
            # FIX UI-01: strat_3 estava fundida com strat_2 num or-chain, sumindo silenciosamente.
            # O engine precisa das 3 estrategias para votar (min_votes pode ser 2 ou 3).
            "consensus_strategies": [],
            # ── Protocolo Neural ──────────────────────────────────────────────
            "neural_window_size": getattr(self, "entry_neural_window", None) and self.entry_neural_window.get() or "5",
            "neural_stake_0": self._neural_stake_entries[0].get() if hasattr(self, "_neural_stake_entries") and 0 in self._neural_stake_entries else "2.00",
            "neural_stake_1": self._neural_stake_entries[1].get() if hasattr(self, "_neural_stake_entries") and 1 in self._neural_stake_entries else "2.00",
            "neural_stake_2": self._neural_stake_entries[2].get() if hasattr(self, "_neural_stake_entries") and 2 in self._neural_stake_entries else "4.00",
            "neural_stake_3": self._neural_stake_entries[3].get() if hasattr(self, "_neural_stake_entries") and 3 in self._neural_stake_entries else "8.00",
            "neural_stake_4": self._neural_stake_entries[4].get() if hasattr(self, "_neural_stake_entries") and 4 in self._neural_stake_entries else "16.00",
            "neural_stake_5": self._neural_stake_entries[5].get() if hasattr(self, "_neural_stake_entries") and 5 in self._neural_stake_entries else "4.00",
            "neural_brake_min_stake":  getattr(self, "entry_neural_brake",    None) and self.entry_neural_brake.get()    or "8.00",
            "neural_profit_safe":      self.var_neural_profit_safe.get() if hasattr(self, "var_neural_profit_safe") else True,
            "neural_profit_safe_drop": self.entry_neural_safe_drop.get() if hasattr(self, "entry_neural_safe_drop") else "15.00",
            "neural_bote_maximo_vote": self.var_neural_bote_vote.get() if hasattr(self, "var_neural_bote_vote") else True,
            # ── Protocolo Neural V2 ────────────────────────────────────────────
            "neural_v2_risk_block": getattr(self, "entry_neural_v2_risk_block", None) and self.entry_neural_v2_risk_block.get() or "60",
            "neural_v2_risk_lower": getattr(self, "entry_neural_v2_risk_lower", None) and self.entry_neural_v2_risk_lower.get() or "35",
        }

    # =========================================================================
    # PERSISTÊNCIA
    # =========================================================================

    def load_config(self) -> dict:
        defaults = {
            "email": "", "password": "", "account_type": "PRACTICE",
            "amount": "2.0", "timeframe": "1 min (60s)",
            "strategy": "MHI (Minoria)", "stop_win": "50.0", "stop_loss": "50.0",
            "min_payout": "80", "management": "Martingale",
            "martingale_factor": "2.0", "martingale_levels": "2", "soros_levels": "3",
            # suporta chave nova (tg_token) e legada (telegram_token)
            "tg_token": "", "tg_chat_id": "",
            "telegram_token": "", "telegram_chat_id": "",
            "session_duration": "60", "stop_only_profit": False,
            "stop_loss_lock_enabled": True,
            "confluences_list": [], "confluence_period": "14",
            "confluence_configs": {},
            "use_cataloger": False, "use_best_signal_selection": False, "use_strategy_switch": False,
            "strategy_switch_b": "MHI (Minoria)", "strategy_switch_ops": "5", "strategy_switch_wr": "50",
            "sw_b_confluences_list": [], "sw_b_use_trend_filter": False, "sw_b_use_doji_filter": False,
            "sw_b_use_rate_filter": False, "sw_b_use_balance_filter": False, "sw_b_use_spike_filter": False,
            "use_rate_filter": False, "use_trend_filter": False,
            "use_strong_trend_filter": False, "strong_trend_adx_min": "22",
            "market_type": "Ambos", "use_pre_backtest": False,
            "use_top_assets_filter": False,
            "top_assets_after_ops": "30",
            "top_assets_min_wr": "70",
            "top_assets_min_assets": "20",
            "use_realtime_payout": False, "use_remote_control": False,
            "mute_system_alerts": False,
            "send_entry_chart": False, "use_auto_ia": False,
            "use_atomic_clock": False, "use_market_thermometer": False,
            "use_doji_filter": False, "doji_max": "2", "entry_delay": "0.0",
            "use_candle_balance_filter": False, "use_spike_filter": False, "spike_filter_mult": "3.0",
            "use_quality_filter": True, "qf_block_synthetic": True, "qf_block_exotic_fx": True,
            "qf_block_meme_crypto": True, "qf_block_us_stocks_hours": True,
            "use_living_brain": True,
            "living_brain_block_risk": "78",
            "living_brain_warn_risk": "62",
            "living_brain_min_ops": "3",
            "living_brain_horizon_h": "24",
            "living_brain_shadow_enabled": True,
            "living_brain_regime_enabled": True,
            "living_brain_masa_pressure": True,
            "living_brain_pattern_pause_min": "10",
            "use_news_filter": False, "ttz_block_red": True, "ttz_block_orange": True,
            "ttz_block_yellow": False, "ttz_block_green": False,
            "use_adaptive_martingale": False,
            "use_mart_recovery": False, "mart_recovery_from_gale": "2",
            "use_recovery_cycles": False, "recovery_cycles_count": "2",
            "masaniello_wins": "6", "masaniello_total": "10",
            "masaniello_capital": "100", "masaniello_payout": "80",
            "masaniello_protection": "Conservador",
            "masaniello_guard_enabled": False,
            "masaniello_guard_loss_streak": "4",
            "masaniello_guard_top_n": "2",
            "masaniello_guard_min_ops": "2",
            "masaniello_guard_bt_candles": "100",
            "masaniello_guard_anti_loop_min": "5",
            "masaniello_guard_expand_top_n": "5",
            "masaniello_guard_pause_min": "10",
            "use_global_loss_pause": False,
            "global_loss_pause_streak": "3",
            "global_loss_pause_minutes": "20",
            "use_session_duration": True, "use_ttz_autopause": False,
            "surf_flag_pattern": False, "surf_breakout_confirm": False,
            "surf_tweezer_bonus": False,
            "use_daily_report": False, "daily_report_time": "23:55",
            "use_pin_lock": False, "app_pin": "",
            "use_scheduler": False, "scheduler_start_time": "09:00",
            "theme": "Dark (Padrão)", "use_multi_timeframe": False,
            # Parâmetros FIT
            "fit_ma_fast": "1", "fit_ma_slow": "34", "fit_signal": "5",
            # Parâmetros FIT V2
            "fit2_ma_fast": "1", "fit2_ma_slow": "34", "fit2_signal": "5",
            "fit2_trend": "100", "fit2_slope_bars": "5", "fit2_strength": "0.30",
            # Parâmetros SEAL
            "seal_ma_fast_period": "5", "seal_ma_slow_period": "8",
            "seal_ma_trend_period": "100", "seal_ma_avg": "2",
            "seal_sync_resolution": "300", "seal_filter_resolution": "300",
            "seal_signal_period": "5",
            "seal_use_engulfing_ma_aligned": False,
            "seal_use_macd_cross": False, "seal_use_macd_zero": False,
            "seal_use_histo_zero": False,
            # ── HYDRA OTC V2 ──────────────────────────────────────────────────
            "hydra_v2_min_payout": "85",
            "hydra_v2_safety_margin": "7",
            "hydra_v2_asset_max_loss_streak": "3",
            "hydra_v2_quarantine_min": "20",
            "hydra_v2_min_signals_eval": "10",
            "hydra_v2_min_asset_wr_pct": "0",
            "hydra_v2_shadow_mode": "confirmativo",
            "hydra_v2_block_lateral": True,
            "hydra_v2_block_hostile": True,
            "hydra_v2_use_shadow": True,
            "hydra_v2_shadow_same_direction": True,
            "hydra_v2_brain_enabled": True,
            "hydra_v2_brain_max_risk": "72",
            "hydra_v2_brain_caution_risk": "55",
            "hydra_v2_brain_caution_margin": "8",
            "hydra_v2_bt_limiter_enabled": False,
            "hydra_v2_bt_candles": "100",
            "hydra_v2_bt_min_wr": "60",
            "hydra_v2_bt_min_ops": "3",
            "hydra_v2_bt_dynamic_enabled": False,
            "hydra_v2_bt_rebalance_ops": "10",
            "hydra_v2_bt_replace_worst": "3",
            "hydra_v2_bt_dynamic_min_ops": "2",
            "hydra_v2_global_guard_enabled": True,
            "hydra_v2_global_loss_streak_pause": "3",
            "hydra_v2_global_wr_window": "10",
            "hydra_v2_global_min_wr": "45",
            "hydra_v2_global_pause_min": "8",
            "hydra_v2_ico_strict_personality": True,
            "hydra_v2_vwlr_enabled": True,
            "hydra_v2_vwlr_global_pause_enabled": True,
            "hydra_v2_vwlr_global_pause_min": "5",
            "max_assets_per_scan": "25",
            "hydra_v2_min_score_no_shadow": "80",
            # ── HYDRA OTC V3.1 — Guardian Anti-Armadilha ──────────────────────
            "hydra_v3_min_payout":               "82",
            "hydra_v3_min_score_gap":            "12",
            "hydra_v3_hostile_persona_min_score":"80",
            "hydra_v3_max_trap_risk":            "55",
            "hydra_v3_caution_after_losses":     "2",
            "hydra_v3_pause_losses_in_window":   "3",
            "hydra_v3_caution_min_score":        "82",
            "hydra_v3_pause_min_score":          "95",
            "hydra_v3_min_asset_wr":             "50",
            "hydra_v3_block_neutral":            True,
            "hydra_v3_neutral_extreme_score":    "85",
            "hydra_v3_pause_window":             "5",
            # ── Algoritmo Genético ────────────────────────────────────────────
            # ── OVERDRIVE SHADOW ──────────────────────────────────────────────
            "os_shadow_levels": "2", "os_overdrive_amount": "20.00",
            "os_gale_multipliers_str": "1.25, 1.0",
            "os_gale_multipliers": [1.25, 1.0],
            "os_use_adaptive": False,
            "os_use_soros": True,
            "os_force_cycle": False,
            # ── Consenso Multi-Estratégia ─────────────────────────────────────
            "use_multi_consensus": False, "consensus_min_votes": "2",
            "consensus_strategies": [],
            # ── Protocolo Neural ──────────────────────────────────────────────
            "neural_window_size": "5",
            "neural_stake_0": "2.00", "neural_stake_1": "2.00",
            "neural_stake_2": "4.00", "neural_stake_3": "8.00",
            "neural_stake_4": "16.00", "neural_stake_5": "4.00",
            "neural_brake_min_stake":  "8.00",
            "neural_profit_safe":      False,
            "neural_profit_safe_drop": "15.00",
            "neural_bote_maximo_vote": True,
            # V2 defaults (conservador OTC)
            "neural_v2_risk_block": "60",
            "neural_v2_risk_lower": "35",
            # BUSTERS
            "busters_f1_limit": "17.00",
            "busters_f3_recovery_pct": "50",
            "busters_guard_enabled": True,
            "busters_guard_loss_limit": "2",
            "busters_guard_min_stake": "2.00",
            "busters_guard_win_target": "2",
            "busters_progressive_enabled": False,
            "busters_progressive_mult": "2.0",
            "busters_progressive_max_entries": "4",
            "busters_auto_cycle": False,
            "busters_same_asset": False,
            # REGENESIS TOP
            "regenesis_recovery_pct": "100",
            "regenesis_test_stake": "2.00",
            "regenesis_test_ops": "10",
            "regenesis_start_after_losses": "3",
            "regenesis_min_wr": "55",
            "regenesis_min_ops": "2",
            "regenesis_top_n": "4",
            "regenesis_caution_recovery_pct": "50",
            "regenesis_caution_test_ops": "10",
            "regenesis_max_stake_mult": "5",
            # ORION VAULT TURBO
            "orion_probe_stake": "2.00",
            "orion_probe_ops": "12",
            "orion_top_n": "3",
            "orion_min_asset_ops": "3",
            "orion_min_asset_wr": "65",
            "orion_recovery_pct": "30",
            "orion_turbo_recovery_pct": "60",
            "orion_critical_debt_pct": "45",
            "orion_max_stake_mult": "6",
            "orion_max_burst_wins": "2",
            "orion_freeze_ops": "2",
            "orion_debt_probe_max": "3",
            "orion_fallback_wr": "50",
            "orion_hybrid_cycle_trades": "6",
            "orion_hybrid_target_wins": "4",
            "orion_hybrid_recovery_pct": "30",
            "orion_hybrid_turbo_pct": "50",
            "orion_hybrid_soros_steps": "2",
            "orion_hybrid_soros_reinvest_pct": "70",
            "orion_hybrid_micro_gales": "1",
            "orion_hybrid_micro_gale_mult": "1.45",
            "orion_hybrid_stop_buffer_pct": "92",
            "orion_hybrid_busters_boost": True,
            # ── BUSTERS 2.0 ───────────────────────────────────────────────────
            "b20_use_guardian": True, "b20_use_asset_memory": True,
            "b20_block_neutral_f2": True,
            "b20_f1_limit": "10.00",
            "b20_recovery_pct_f2": "70", "b20_f2_max_attempts": "2",
            "b20_score_min_f2": "80", "b20_trap_max_f2": "55",
            "b20_f2_pause_min": "5", "b20_trust_min_f2": "55",
            "b20_f3_debt_pct": "50", "b20_recovery_pct_f3": "50",
            "b20_score_min_f3": "90", "b20_trap_max_f3": "50",
            "b20_f3_max_fails": "2", "b20_f3_pause_min": "5",
            "b20_trust_min_f3": "60",
            "b20_f4_debt_pct": "70", "b20_f4_recovery_pct": "20",
            "b20_f4_stake": "base",
            "b20_score_min_f4": "95", "b20_trap_max_f4": "45",
            "b20_f4_pause_min": "10", "b20_f4_max_losses": "2",
            "b20_f4_back_f3_pct": "70", "b20_f4_back_f2_pct": "40",
            "b20_trust_min_f4": "65",
            "b20_trust_initial": "50",
            "b20_block_after_f2": "10", "b20_block_after_f3": "15",
            "b20_block_after_f4": "30",
        }
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                return _sanitize_removed_features_config({**defaults, **loaded})
            except Exception:
                pass
        return _sanitize_removed_features_config(defaults)

    def _gaf_calcular_maos(self):
        """
        Calcula automaticamente os valores das MÃO 1, MÃO 2 e MÃO 3 do G.A.F.
        a partir da Unidade Base (MÃO 0), do Payout Mínimo configurado e do
        perfil de risco escolhido (Conservador / Moderado / Extremo).

        Fórmula (martingale ajustado por payout): para recuperar um prejuízo
        acumulado P e ainda fechar com lucro-alvo L na mão seguinte, a entrada
        necessária é:

            entrada = (P + L) / payout

        Onde L (lucro-alvo por mão) é definido pelo perfil:
          - Conservador: L = 0                → só cobre o prejuízo, sem sobra.
          - Moderado:    L = 1x Unidade Base   → cobre o prejuízo + 1 unidade de lucro.
          - Extremo:     L cresce a cada mão   → prioriza resgatar tudo de uma vez
                          nas mãos finais, aceitando risco maior.

        As mãos são encadeadas: o prejuízo considerado na MÃO 2 já inclui o
        que foi perdido na MÃO 0 e na MÃO 1 (mesma lógica para a MÃO 3).
        Os campos continuam 100% editáveis manualmente após o cálculo — isto
        é apenas uma sugestão de preenchimento.
        """
        try:
            base = float(self.entry_gaf_mao0.get().replace(",", "."))
        except (ValueError, AttributeError):
            messagebox.showwarning(
                "G.A.F.", "Preencha um valor numérico válido na Unidade Base (MÃO 0) antes de calcular.")
            return
        if base <= 0:
            messagebox.showwarning("G.A.F.", "A Unidade Base (MÃO 0) deve ser maior que zero.")
            return

        try:
            payout_txt = self.entry_gaf_payout_min.get().replace(",", ".")
            payout_pct = float(payout_txt) if payout_txt.strip() else 86.0
        except (ValueError, AttributeError):
            payout_pct = 86.0
        payout = max(0.01, min(0.99, payout_pct / 100.0 if payout_pct > 1.0 else payout_pct))

        perfil = self.combo_gaf_perfil.get() or "Moderado"

        # Lucro-alvo (em unidades de MÃO 0) que cada mão tenta embutir além
        # de apenas cobrir o prejuízo acumulado.
        if perfil == "Conservador":
            lucro_alvo = [0.0, 0.0, 0.0]      # só recupera, sem sobra — progressão mais suave
        elif perfil == "Extremo":
            lucro_alvo = [1.0, 1.5, 2.5]      # mãos finais mais agressivas — resgate concentrado
        else:  # Moderado
            lucro_alvo = [1.0, 1.0, 1.0]      # cobre prejuízo + 1 unidade de lucro em cada mão

        # MÃO 0 perde `base`. MÃO 1 precisa recuperar esse prejuízo + lucro-alvo.
        prejuizo_acumulado = base
        mao1 = (prejuizo_acumulado + lucro_alvo[0] * base) / payout

        # Se a MÃO 1 também perder, o prejuízo acumulado cresce (base + mao1).
        prejuizo_acumulado += mao1
        mao2 = (prejuizo_acumulado + lucro_alvo[1] * base) / payout

        # Se a MÃO 2 também perder, acumula mais uma vez para a MÃO 3 (resgate extremo).
        prejuizo_acumulado += mao2
        mao3 = (prejuizo_acumulado + lucro_alvo[2] * base) / payout

        self.entry_gaf_mao1.delete(0, "end"); self.entry_gaf_mao1.insert(0, f"{mao1:.2f}")
        self.entry_gaf_mao2.delete(0, "end"); self.entry_gaf_mao2.insert(0, f"{mao2:.2f}")
        self.entry_gaf_mao3.delete(0, "end"); self.entry_gaf_mao3.insert(0, f"{mao3:.2f}")

        self.user_config["gaf_perfil_risco"] = perfil
        try:
            self._log(
                f"🧮 G.A.F. — Mãos calculadas ({perfil}) a partir de MÃO 0=R${base:.2f} | "
                f"payout={payout*100:.0f}% → Mão1=R${mao1:.2f} | Mão2=R${mao2:.2f} | Mão3=R${mao3:.2f}",
                "INFO")
        except Exception:
            pass  # log é best-effort; não deve impedir o cálculo/preenchimento dos campos

    @staticmethod
    def _atomic_replace_with_retry(tmp_path, final_path, retries=8, base_delay=0.08):
        """Mesma lógica de retry do lado do engine (ver
        BotEngine._atomic_replace_with_retry) — duplicada aqui de propósito
        porque UI e engine são processos separados (módulos independentes),
        não vale a pena acoplar os dois arquivos por uma função utilitária
        pequena como essa. Ver FIX WINERROR5-CONFIG-CONCORRENTE."""
        last_exc = None
        for attempt in range(retries):
            try:
                os.replace(tmp_path, final_path)
                return
            except PermissionError as exc:
                last_exc = exc
                time.sleep(base_delay * (1.5 ** attempt))
            except OSError as exc:
                last_exc = exc
                if getattr(exc, "winerror", None) not in (5, 32):
                    break
                time.sleep(base_delay * (1.5 ** attempt))
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass
        raise last_exc

    def save_config(self, sync: bool = False):
        """Salva configuração em disco.
        sync=True: grava no thread atual (obrigatório ao fechar a janela).
        sync=False: grava em thread daemon (uso normal durante a sessão).
        FIX BUG-UI-A: escrita atômica (tmp + os.replace) para evitar que
        uma queda de energia/processo durante o write corrompa o config.
        """
        config = _sanitize_removed_features_config(self._collect_full_config())

        def _write():
            try:
                payload = dict(config)
                try:
                    if os.path.exists(self.config_file):
                        with open(self.config_file, "r", encoding="utf-8") as f:
                            current = json.load(f)
                        if isinstance(current, dict):
                            current.update(config)
                            payload = current
                except Exception:
                    payload = dict(config)
                payload = _sanitize_removed_features_config(payload)
                tmp = f"{self.config_file}.{os.getpid()}.{threading.get_ident()}.tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(payload, f, indent=4)
                self._atomic_replace_with_retry(tmp, self.config_file)
            except Exception:
                pass

        if sync:
            _write()
        else:
            threading.Thread(target=_write, daemon=True).start()

    def _load_trades_db(self) -> dict:
        if os.path.exists(self.trades_db_file):
            try:
                with open(self.trades_db_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def _load_strategy_perf_ui(self) -> list:
        """Carrega histórico persistente de performance de estratégias."""
        if os.path.exists(self.strategy_perf_file):
            try:
                with open(self.strategy_perf_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                rows = []
                for key, vals in data.items():
                    parts = key.split("|||")
                    if len(parts) != 3:
                        continue
                    strategy, confluencias, gerenciamento = parts
                    rows.append({
                        "strategy":      strategy,
                        "confluencias":  confluencias,
                        "gerenciamento": gerenciamento,
                        "wins":   vals.get("wins",   0),
                        "losses": vals.get("losses", 0),
                    })
                return rows
            except Exception:
                pass
        return []

    def _update_db_preview(self):
        try:
            for row in self.tree_db_preview.get_children():
                self.tree_db_preview.delete(row)
            today = date.today()
            _dias = ["Seg","Ter","Qua","Qui","Sex","Sáb","Dom"]
            for i in range(29, -1, -1):
                d      = today - timedelta(days=i)
                key    = d.strftime("%Y-%m-%d")
                entry  = self.trades_db.get(key, {})
                wins   = entry.get("wins",   0)
                losses = entry.get("losses", 0)
                profit = entry.get("profit", 0.0)
                total  = wins + losses
                p_str  = f"+${profit:.2f}" if profit >= 0 else f"-${abs(profit):.2f}"
                wr_str = f"{wins/total*100:.0f}%" if total > 0 else "—"
                dia    = _dias[d.weekday()]
                if total == 0:
                    status = "—"
                    tag = "neutral"
                elif profit >= 0:
                    status = "✅ Positivo"
                    tag = "pos"
                else:
                    status = "❌ Negativo"
                    tag = "neg"
                self.tree_db_preview.insert("", tk.END,
                    values=(key, dia, total, wins, losses, wr_str, p_str, status),
                    tags=(tag,))
            # Atualiza cards de totais se existirem
            try:
                all_w = all_l = 0; all_p = 0.0
                for entry in self.trades_db.values():
                    all_w += entry.get("wins",0)
                    all_l += entry.get("losses",0)
                    all_p += entry.get("profit",0.0)
                all_t = all_w + all_l
                all_wr = f"{all_w/all_t*100:.1f}%" if all_t > 0 else "0%"
                p_sign = "+" if all_p >= 0 else ""
                p_color = self.colors["success"] if all_p >= 0 else self.colors["danger"]
                self._db_lbl_total.config(text=str(all_t))
                self._db_lbl_wins.config(text=str(all_w))
                self._db_lbl_losses.config(text=str(all_l))
                self._db_lbl_wr.config(text=all_wr)
                self._db_lbl_profit.config(text=f"{p_sign}${all_p:.2f}", fg=p_color)
            except Exception:
                pass
        except Exception:
            pass

    def _db_aggregate(self, period="week"):
        today   = date.today()
        results = []
        if period == "day":
            for i in range(29, -1, -1):
                d     = today - timedelta(days=i)
                key   = d.strftime("%Y-%m-%d")
                entry = self.trades_db.get(key, {})
                results.append((d.strftime("%d/%m"),
                                entry.get("profit", 0.0),
                                entry.get("wins", 0),
                                entry.get("losses", 0)))
        elif period == "week":
            monday = today - timedelta(days=today.weekday())
            for i in range(11, -1, -1):
                ws = monday - timedelta(weeks=i)
                we = ws + timedelta(days=6)
                p = w = l = 0
                d = ws
                while d <= we:
                    e = self.trades_db.get(d.strftime("%Y-%m-%d"), {})
                    p += e.get("profit", 0.0)
                    w += e.get("wins",   0)
                    l += e.get("losses", 0)
                    d += timedelta(days=1)
                results.append((ws.strftime("%d/%m"), round(p, 2), w, l))
        elif period == "month":
            for i in range(11, -1, -1):
                y, m = today.year, today.month - i
                while m <= 0: m += 12; y -= 1
                prefix = f"{y:04d}-{m:02d}"
                p = w = l = 0
                for key, entry in self.trades_db.items():
                    if key.startswith(prefix):
                        p += entry.get("profit", 0.0)
                        w += entry.get("wins",   0)
                        l += entry.get("losses", 0)
                names = ["Jan","Fev","Mar","Abr","Mai","Jun",
                         "Jul","Ago","Set","Out","Nov","Dez"]
                results.append((names[m-1], round(p, 2), w, l))
        return results

    # =========================================================================
    # OFFER DE RESUME DE SESSÃO
    # =========================================================================

    def _offer_resume(self, state: dict):
        if not state:
            return
        try:
            saved_at = state.get("saved_at", "")
            saved_dt = datetime.fromisoformat(saved_at)
            age_min  = (datetime.now() - saved_dt).total_seconds() / 60
            # Tempo negativo = clock pulou (NTP pós-boot) — usa valor absoluto
            age_min  = abs(age_min)
        except Exception:
            self._send_cmd({"cmd": "DISCARD_RESUME"})
            return

        profit = state.get("profit_session", 0.0)
        wins   = state.get("win_count",      0)
        losses = state.get("loss_count",     0)

        # Se os dados estão zerados mas o arquivo existe, avisa o usuário
        _has_data = wins > 0 or losses > 0 or abs(profit) > 0.01
        _data_warn = "" if _has_data else "\n⚠️ Dados zerados — a sessão pode não ter sido salva corretamente.\n"

        msg = (f"Sessão interrompida encontrada!\n\n"
               f"Lucro: ${profit:.2f}  |  Placar: {wins}W × {losses}L\n"
               f"Salva há {int(age_min)} minuto(s).\n"
               f"{_data_warn}\n"
               f"Deseja retomar de onde parou?")
        answer = messagebox.askyesno("Retomar Sessão?", msg)
        if answer:
            if self.is_connected:
                self._send_cmd({"cmd": "RESUME_SESSION", "state": state})
            else:
                self._pending_resume = state
                self._append_log("⏳ Sessão pendente de retomada. Conecte-se para continuar.", "WARN")
        else:
            self._send_cmd({"cmd": "DISCARD_RESUME"})

    def _restore_table_from_state(self, state: dict):
        """Preenche a tabela de histórico com os trades da sessão restaurada."""
        self._restore_pending_trades = list(state.get("session_trades_log", []))
        self._restore_table_batch(0)

    def _restore_table_batch(self, start: int = 0):
        trades = getattr(self, "_restore_pending_trades", [])
        if not trades:
            return
        end = min(start + 60, len(trades))
        for idx in range(start, end):
            t = trades[idx]
            result = t.get("result", "")
            # FIX BUG-UI-C: EMPATE não é "loss" — antes colorava de vermelho na restauração
            if result == "WIN":
                tag = "win"
            elif result == "EMPATE":
                tag = "empate"
            else:
                tag = "loss"
            self.add_to_table(
                t.get("hora",   ""),
                t.get("ativo",  ""),
                t.get("dir",    ""),
                result,
                t.get("lucro",  ""),
                tag,
                t.get("info",   ""),
            )
        if end < len(trades):
            self.root.after(1, lambda e=end: self._restore_table_batch(e))
        else:
            self._restore_pending_trades = []

    # =========================================================================
    # TTZ (atualização manual via botão)
    # =========================================================================

    def _refresh_ttz(self):
        def _do():
            from iq_bot_engine import TTZFilter
            ttz = TTZFilter()
            ok  = ttz.update()
            if ok:
                slot = ttz.get_current_slot()
                if slot:
                    clbl = TTZFilter.COLOR_LABEL.get(slot['color'], slot['color'])
                    msg  = f"TTZ: {clbl} — {slot['label']}"
                else:
                    msg  = "TTZ: Atualizado — sem slot ativo agora"
                color = self.colors["success"]
            else:
                msg   = "TTZ: falha ao atualizar"
                color = self.colors["danger"]
            self.root.after(0, lambda: self.lbl_ttz_status.config(text=msg, fg=color))
        threading.Thread(target=_do, daemon=True).start()

    # =========================================================================
    # DICIONÁRIO DE DICAS DE ESTRATÉGIA (18 estratégias mapeadas)
    # =========================================================================
    _STRATEGY_TIPS = {
        "MHI (Minoria)": {
            "desc":        "Aposta na cor minoritária dos últimos 3 candles. Funciona melhor em mercados laterais sem tendência forte.",
            "confluences": ["StochRSI", "Bollinger Bands", "RSI", "Choppiness Index", "Suporte e Resistência"],
            "filters":     ["📉 Filtro Tendência (SMA 100) — bloqueia entrada contra tendência", "🕯️ Bloquear se houver Dojis", "📊 Backtest Pré-Voo"],
            "avoid":       "Evite em tendências fortes (ADX > 30). MHI é reversão — em tendência vira sequência de loss.",
        },
        "Alternada": {
            "desc":        "Alterna CALL e PUT sem olhar as velas. Para mercados em chop sem direção.",
            "confluences": ["Bollinger Bands", "ATR (Volatilidade)", "Choppiness Index", "Volatilidade Adaptativa"],
            "filters":     ["⚓ Filtro Repetição (Taxa)", "📊 Backtest Pré-Voo"],
            "avoid":       "Em qualquer tendência perde sistematicamente. Use só em OTC ou consolidação comprovada.",
        },
        "Padrão 23 (Reversão 2)": {
            "desc":        "2 candles consecutivos da mesma cor → entrada contra. Sinal mínimo de reversão.",
            "confluences": ["RSI", "Bollinger Bands", "Estocástico", "Choppiness Index", "Suporte e Resistência"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "🕯️ Bloquear se houver Dojis"],
            "avoid":       "Com só 2 candles o padrão é fraco. Use no mínimo 2 confluências confirmando.",
        },
        "Padrão 32 (Reversão 3)": {
            "desc":        "3 candles consecutivos da mesma cor → entra na direção CONTRÁRIA (reversão). Versão mais forte do Padrão 23.",
            "confluences": ["RSI", "Bollinger Bands", "Estocástico", "Choppiness Index", "Suporte e Resistência", "PSAR"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "🕯️ Bloquear se houver Dojis", "📊 Backtest Pré-Voo"],
            "avoid":       "Em tendências fortes o mercado pode continuar — exige confirmação de reversão.",
        },
        "3 Mosqueteiros (Tendência 3)": {
            "desc":        "3 candles iguais → entra NA MESMA direção. Clássico '3 White Soldiers'. Segue força de tendência.",
            "confluences": ["MACD", "ADX", "Pearson Correlation", "Donchian", "Heikin-Ashi Trend"],
            "filters":     ["🕐 Multi-Timeframe (M1→M5)", "📉 Filtro Tendência (SMA 100)", "🌡️ Termômetro de Mercado"],
            "avoid":       "Não use após gap ou notícia — o movimento pode ser espúrio. Verifique TTZ.",
        },
        "Tsunami (Aceleração)": {
            "desc":        "Detecta aceleração de movimento: velas ficando progressivamente maiores na mesma direção.",
            "confluences": ["ATR (Volatilidade)", "Pearson Correlation", "Donchian", "ADX"],
            "filters":     ["🌡️ Termômetro de Mercado", "📉 Filtro Tendência (SMA 100)"],
            "avoid":       "Aceleração pode ser exaustão final. Combine com ADX — se ADX muito alto, pode ser clímax.",
        },
        "Torre Gêmea (Engolfo)": {
            "desc":        "Detecta padrão de engolfo: vela atual engole a anterior com tamanho maior. Reversão de força.",
            "confluences": ["Vela de Momentum", "Divergência RSI", "Suporte e Resistência", "Keltner Channel"],
            "filters":     ["🕯️ Bloquear se houver Dojis", "📊 Backtest Pré-Voo"],
            "avoid":       "Engolfo em tendência pode ser apenas pullback. Confirme com Divergência RSI antes de entrar.",
        },
        "O Ninho (Harami/Inside Bar)": {
            "desc":        "Detecta Inside Bar: vela atual dentro da vela anterior. Indica compressão antes de breakout.",
            "confluences": ["Bollinger Bands", "ATR (Volatilidade)", "Volatilidade Adaptativa"],
            "filters":     ["📊 Backtest Pré-Voo", "💲 Validar Payout na Entrada"],
            "avoid":       "Inside Bar em trending market pode ser pull-back. Confirme com a tendência maior antes.",
        },
        "Leque de Médias (Rei das Binárias)": {
            "desc":        "SMA21 (tendência macro) + EMA7/EMA5 (linha de entrada) + EMA3 (gatilho rápido). "
                            "Opera só a favor da SMA21: entra no toque de retração na EMA5/EMA7, ou na abertura "
                            "do leque quando a EMA3 cruza as demais. Recomendada em M15 — nas médias curtas do "
                            "vídeo original (M1) o ruído é maior.",
            "confluences": ["ADX", "EMA Slope (Direção da Média)", "Consistência Direcional"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "📊 Backtest Pré-Voo"],
            "avoid":       "Falha em mercado lateral (regra do próprio autor). Em M1 sem gale, o índice de loss "
                            "tende a ser alto pelos falsos cruzamentos das médias curtas.",
        },
        "Exaustão (Reversão 5)": {
            "desc":        "5 candles consecutivos da mesma cor → reversão. Sinal de exaustão máxima de movimento.",
            "confluences": ["RSI", "StochRSI", "Choppiness Index", "Safe Keltner", "Suporte e Resistência"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "⚓ Filtro Repetição (Taxa)", "📊 Backtest Pré-Voo"],
            "avoid":       "Em tendência fortíssima 5 candles viram 8. Verifique ADX < 30 antes de contra-tender.",
        },
        "Momentum (Vela de Força)": {
            "desc":        "Detecta vela de corpo grande (>2x a média) indicando força real no movimento.",
            "confluences": ["Vela de Momentum", "Força de Volume (CPI)", "ADX"],
            "filters":     ["🕐 Multi-Timeframe (M1→M5)", "📉 Filtro Tendência (SMA 100)"],
            "avoid":       "Vela grande pode ser clímax de exaustão. Confirme com o contexto — verifique se é início ou fim do movimento.",
        },
        "Escalada (Tendência Contínua)": {
            "desc":        "Detecta topos e fundos ascendentes/descendentes — estrutura de mercado em tendência.",
            "confluences": ["EMA", "ADX", "MACD", "Pearson Correlation", "Donchian"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "🕐 Multi-Timeframe (M1→M5)", "🌡️ Termômetro de Mercado"],
            "avoid":       "Topos/fundos em chop = falso sinal. Espere ADX > 20 antes de usar.",
        },
        "Correnteza (Fluxo de Tendência M5)": {
            "desc":        "Tendência via EMA9/EMA21 + inclinação, com TOLERÂNCIA a pullback (só o close precisa respeitar a EMA21). Pensada para M5. Filtro de exaustão: ADX >= 22, ADX não pode estar em queda forte, e Choppiness Index < 61.8.",
            "confluences": ["EMA", "ADX", "Choppiness Index", "MACD", "Suporte e Resistência"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "🕐 Multi-Timeframe (M1→M5)"],
            "avoid":       "Cuidado logo após um impulso forte esfriar: a EMA (lagging) pode ainda apontar tendência por inércia. Se ver entradas assim, suba mais o cf_adx_min ou aperte a tolerância de 0.90 no adx_not_dying (código do engine).",
        },
        "Catalogador de Padrões (Velas Históricas)": {
            "desc":        "Correlação histórica: varre as últimas 150 velas, procura ocorrências passadas do padrão de cor que está se formando agora (3/4/5 velas) e segue o que historicamente veio depois, só se houver confiança estatística (Wilson Lower Bound) suficiente.",
            "confluences": ["Nenhuma — a evidência já é o próprio histórico de padrões"],
            "filters":     ["📊 Backtest Pré-Voo", "⚓ Filtro Repetição (Taxa)"],
            "avoid":       "Padrões passados não garantem repetição — em teste com dados 100% aleatórios ela ainda gera sinal em ~8% dos casos (múltiplas comparações estatísticas). Se quiser mais rigor, suba pat_cf_min_wlb (0.58→0.65) ou pat_cf_min_samples (8→12) no código do engine.",
        },
        "Lógica de Preço (Price Logic)": {
            "desc":        "Price Action puro: analisa estrutura de candles sem indicadores. Máxima flexibilidade.",
            "confluences": ["VWAP", "ATR (Volatilidade)", "Fractais", "Zona de Valor"],
            "filters":     ["📊 Backtest Pré-Voo", "⚓ Filtro Repetição (Taxa)", "💲 Validar Payout na Entrada"],
            "avoid":       "Não empilhe indicadores — essa estratégia funciona pela simplicidade. Confluências demais = paralisia.",
        },
        "RSI Extremo": {
            "desc":        "Entra quando RSI atinge extremos: < 30 sobrevendido = CALL, > 70 sobrecomprado = PUT.",
            "confluences": ["StochRSI", "Bollinger Bands", "Estocástico", "Zona de Valor"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "📊 Backtest Pré-Voo", "🕯️ Bloquear se houver Dojis"],
            "avoid":       "Em tendência forte o RSI pode ficar no extremo por muitas velas. Se ADX > 40, não opere contra.",
        },
        "MACD Cruzamento": {
            "desc":        "Entra no cruzamento MACD x Sinal. MACD > Sinal = CALL. MACD < Sinal = PUT.",
            "confluences": ["EMA", "ADX", "RSI", "Pearson Correlation", "Donchian"],
            "filters":     ["🕐 Multi-Timeframe (M1→M5)", "📉 Filtro Tendência (SMA 100)"],
            "avoid":       "Cruzamentos MACD em chop geram muitos falsos sinais. Use ATR (Volatilidade) para confirmar volatilidade.",
        },
        "Bollinger Reversal": {
            "desc":        "Entra quando preço toca a banda de Bollinger — reversão em direção à média.",
            "confluences": ["RSI", "Estocástico", "Keltner Channel", "Safe Keltner", "Suporte e Resistência"],
            "filters":     ["⚓ Filtro Repetição (Taxa)", "📊 Backtest Pré-Voo", "🕯️ Bloquear se houver Dojis"],
            "avoid":       "Bandas em expansão (squeeze saindo) = breakout — não use reversão. Espere bandas estáveis.",
        },
        "EMA Cross": {
            "desc":        "EMA 9 cruzando EMA 21. EMA9 > EMA21 = CALL, EMA9 < EMA21 = PUT.",
            "confluences": ["MACD", "ADX", "RSI", "Pearson Correlation", "Donchian"],
            "filters":     ["🕐 Multi-Timeframe (M1→M5)", "📉 Filtro Tendência (SMA 100)"],
            "avoid":       "Em lateralização o cruzamento EMA fica alternando rápido (whipsaw). Valide com ADX > 20.",
        },
        "Sequência Fibonacci": {
            "desc":        "SMA de 5 períodos como referência. Preço abaixo da SMA5 = CALL (retorno à média), acima = PUT.",
            "confluences": ["RSI", "Bollinger Bands", "VWAP", "Zona de Valor"],
            "filters":     ["📊 Backtest Pré-Voo", "⚓ Filtro Repetição (Taxa)", "🕯️ Bloquear se houver Dojis"],
            "avoid":       "Em tendência o preço pode ficar acima/abaixo da SMA5 por muitas velas. Filtre com ADX.",
        },
        "Fibo + Estocástico (Pullback Institucional)": {
            "desc":        "Baseada no vídeo do canal 'Paulo Fenix do Mercado'. Pullback A FAVOR da tendência "
                            "macro (ADX(21) >= 20 obrigatório — não opera em lateralização; período subido de "
                            "14 para 21 pra não inverter o DI no meio do próprio pullback). Traça Fibonacci na "
                            "última pernada (swing de 34 candles) e exige que o preço toque a zona de 50%–61.8% "
                            "de retração (tolerância de 1.5% do range, igual à Sequência Fibonacci) AO MESMO "
                            "TEMPO que o Estocástico modificado (%K=8, %D=3) esteja rompendo a zona extrema "
                            "(>80 sobrecomprado para venda, <20 sobrevendido para compra), com a vela de toque "
                            "'esticada' (range >= 1.15x ATR). Só usa velas fechadas.",
            "confluences": ["ADX", "Estocástico", "Suporte e Resistência", "ATR (Volatilidade)"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "📊 Backtest Pré-Voo", "💲 Validar Payout na Entrada"],
            "avoid":       "Calibrada para M15 (o autor recomenda M1/M5/Forex, mas em M15 os níveis de Fibonacci "
                            "e o toque institucional tendem a ter mais respeito). Precisa de tendência real — em "
                            "ADX < 20 a estratégia simplesmente não gera sinal, então não force lateralização.",
        },
        "Confluência Tripla (EMA + RSI + Engolfo)": {
            "desc":        "Estratégia criada do zero pra M15, misturando tendência + indicador + padrão de "
                            "vela em 3 camadas independentes. 1) Tendência de contexto via EMA9 x EMA21 (mais "
                            "permissivo que ADX). 2) RSI(9) cruzando a linha de 50 na direção da tendência — "
                            "momentum voltando a favor após um pullback, sem exigir RSI extremo. 3) Engolfo de "
                            "verdade (corpo cobre o corpo anterior) na direção da tendência, na mesma vela em "
                            "que o RSI cruzou. Calibrada por simulação (não no olho) pra dar ~1.5-2 sinais/dia "
                            "em M15, sem viés call/put. Só usa velas fechadas.",
            "confluences": ["ADX", "Bollinger Bands", "Suporte e Resistência"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "📊 Backtest Pré-Voo", "💲 Validar Payout na Entrada"],
            "avoid":       "É nova — sem histórico real ainda. Rode o backtest pré-voo antes de operar com "
                            "Mão Fixa pra ver a frequência e o acerto real no seu ativo. Como o filtro de "
                            "tendência (EMA9/EMA21) é mais permissivo que ADX, ela pode gerar sinais em "
                            "tendências fracas — vale reforçar com o filtro de ADX ou SMA100 se notar muito "
                            "sinal ruim em lateralização.",
        },
        "FIT (@fitrader)": {
            "desc":        "Replica o indicador @fitrader: Buffer1 = SMA_rápida - SMA_lenta. Buffer2 = WMA(Buffer1, sinal). CALL quando Buffer1 cruza para cima. PUT quando cruza para baixo. Padrão: SMA1, SMA34, WMA5.",
            "confluences": ["RSI", "MACD", "ADX"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "📊 Backtest Pré-Voo", "🕐 Multi-Timeframe (M1→M5)"],
            "avoid":       "Em chop gera muitos cruzamentos falsos. Use sempre com ADX > 20. O SMA34 é calibrado para M1 — ajuste para outros TFs.",
        },
        "FIT V2 (@fitrader)": {
            "desc":        "Versão melhorada do FIT. Mantém o crossover SMA/WMA original e adiciona 4 filtros: (A) Força mínima do cruzamento (evita micro-ruído), (B) Momentum crescente pós-cruzamento (evita reversão imediata), (C) Alinhamento com EMA de tendência (evita contra-tendência), (D) Inclinação da SMA lenta (bloqueia mercado lateral). Mínimo: 102 velas.",
            "confluences": ["ADX", "StochRSI"],
            "filters":     ["📊 Backtest Pré-Voo", "🕐 Multi-Timeframe (M1→M5)"],
            "avoid":       "Muito seletiva — gera menos sinais que a FIT original. Ideal para M5 e M15. Em M1 pode ficar longos períodos sem entrada. Ajuste 'Força Mín.' para 0.15–0.20 se quiser mais sinais.",
        },
        "Fractal Pulse (Quebra de Liquidez)": {
            "desc":        "Identifica fractais (pico/fundo de 5 velas). Quando preço rompe o último nível fractal com ATR acima da média = liquidez real sendo consumida.",
            "confluences": ["ATR (Volatilidade)", "ADX", "Donchian", "Suporte e Resistência", "Pearson Correlation"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "🕐 Multi-Timeframe (M1→M5)", "📊 Backtest Pré-Voo"],
            "avoid":       "Fractais exigem mínimo 15 candles. Em ativos com muitos gaps o fractal perde precisão.",
        },
        "Z-Score Reversal (Reversão Estatística)": {
            "desc":        "Z-Score do preço vs média dos últimos 20 candles. Z > +2.2 = sobrecomprado. Z < -2.2 = sobrevendido. Reversão estatística.",
            "confluences": ["RSI", "Safe Keltner", "Keltner Channel", "Suporte e Resistência", "Choppiness Index"],
            "filters":     ["🕯️ Bloquear se houver Dojis", "📊 Backtest Pré-Voo", "⚓ Filtro Repetição (Taxa)"],
            "avoid":       "Em tendência forte o Z pode ficar extremo por muitas velas. ADX > 35 = não opere contra.",
        },
        "Bollinger Squeeze (Explosão de Volatilidade)": {
            "desc":        "Detecta compressão extrema das Bollinger Bands. Quando o preço cruza a banda média com EMA9 > EMA20, indica a direção da explosão.",
            "confluences": ["ATR (Volatilidade)", "MACD", "Donchian", "Keltner Channel", "Pearson Correlation"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "🕐 Multi-Timeframe (M1→M5)", "💲 Validar Payout na Entrada"],
            "avoid":       "Não entre após a explosão já ter ocorrido. Requer 35+ velas para calcular o baseline.",
        },
        "Vórtex (Confluência 3-em-1)": {
            "desc":        "A mais seletiva: exige unanimidade de 3 sistemas — EMA9/21 (tendência), Z-Score (posição estatística) e padrão de velas. Só gera sinal quando os 3 apontam na mesma direção.",
            "confluences": ["MACD", "Pearson Correlation", "Keltner Channel", "Suporte e Resistência", "ADX"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "🕐 Multi-Timeframe (M1→M5)", "📊 Backtest Pré-Voo"],
            "avoid":       "Gera poucos sinais — em sessões curtas pode não operar. Não reduza os critérios de unanimidade.",
        },
        "Dupla Confirmação (RSI+MACD)": {
            "desc":        "Entra APENAS quando RSI e MACD concordam E o MACD cruzou a linha de sinal há ≤ 3 velas. Captura o início do momentum, não o fim. CALL: RSI < 55 + MACD cruzou para cima. PUT: RSI > 45 + MACD cruzou para baixo.",
            "confluences": ["ADX", "EMA", "Pearson Correlation", "Donchian", "Volume Relativo (RVOL)"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "🕐 Multi-Timeframe (M1→M5)", "📊 Backtest Pré-Voo"],
            "avoid":       "Requer 38+ candles para calcular MACD corretamente. Em ativos com histórico curto o backtest será impreciso. Use Backtest Pré-Voo para validar antes de operar ao vivo.",
        },
        "Gravidade (Retorno à Média)": {
            "desc":        "Detecta preços que se afastaram da EMA21 rápido demais e estão exaustos. O limiar é dinâmico (1.2× o ATR do ativo). Filtro de fraqueza: só entra se a vela atual tem corpo menor que a anterior ou pavio longo na direção do movimento.",
            "confluences": ["RSI", "Bollinger Bands", "Safe Keltner", "Suporte e Resistência", "Regime de Volatilidade (VIX-like)"],
            "filters":     ["🕯️ Bloquear se houver Dojis", "📊 Backtest Pré-Voo", "⚓ Filtro Repetição (Taxa)"],
            "avoid":       "Em tendências fortíssimas (ADX > 40) o preço pode continuar se afastando indefinidamente. Combine sempre com Regime de Volatilidade para evitar entrar em explosões de volatilidade.",
        },
        "Relógio (Alternância Cíclica)": {
            "desc":        "Detecta o regime atual do mercado analisando as alternâncias de cor nos últimos 10 candles. ≥6 mudanças = mercado oscilatório → usa MINORIA (reversão). ≤3 mudanças = mercado em tendência → usa MAIORIA (continuação). 4-5 mudanças = zona neutra, sem sinal.",
            "confluences": ["Choppiness Index", "ATR (Volatilidade)", "RSI", "Volume Relativo (RVOL)"],
            "filters":     ["📊 Backtest Pré-Voo", "⚓ Filtro Repetição (Taxa)", "🕯️ Bloquear se houver Dojis"],
            "avoid":       "O detector de regime pode atrasar em transições rápidas (chop → tendência). Ative o Backtest Pré-Voo para confirmar se o regime identificado é válido no ativo escolhido.",
        },
        "SEAL": {
            "desc":        "Estratégia SUP/RES + SEAL (QuadCodeScript). Sinais principais: (1) Setas com texto — bullish/bearish engulfing com close acima/abaixo das 3 MAs, apenas na barra de abertura do período de sync; (2) Double Engulfing — confirmação de engulfing no timeframe de filtro E na vela atual. Sinais opcionais ativáveis: Engulfing+MAs alinhadas, MACD×Sinal, MACD×Zero, Histograma×Zero.",
            "confluences": ["EMA", "MACD", "ADX", "Suporte e Resistência", "Pearson Correlation"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "📊 Backtest Pré-Voo", "🕐 Multi-Timeframe (M1→M5)"],
            "avoid":       "Exige mínimo ~110 velas (MaTrend=100 + margem MACD). Use qnt_velas=150 ou mais. Com timeframe=60s e sync=300s, a barra de sync dispara 1× a cada 5 min — frequência baixa. Ative os opcionais para aumentar entradas. Evite operar em notícias com sinais opcionais ativos.",
        },
        # ── Estratégias antes ausentes da UI ─────────────────────────────
        "Pares de Velas": {
            "desc":        "Analisa padrões de 2 velas consecutivas (engolfo, harami, piercing). Entra na direção da 2ª vela quando ela reverte a 1ª de forma significativa.",
            "confluences": ["Bollinger Bands", "VWAP", "Suporte e Resistência"],
            "filters":     ["🕯️ Filtro Anti-Doji", "📊 Backtest Pré-Voo"],
            "avoid":       "Exige corpo > 60% do range. Dojis e pavios grandes invalidam o padrão.",
        },
        "Diamante (Reversão de Amplitude)": {
            "desc":        "Detecta padrão diamante: amplitude crescente depois decrescente em 7 velas, indicando topo ou fundo de volatilidade e reversão.",
            "confluences": ["ATR (Volatilidade)", "Bollinger Bands", "Volatilidade Adaptativa"],
            "filters":     ["📊 Backtest Pré-Voo"],
            "avoid":       "Exige pelo menos 7 velas claras. Muito raro em mercados planos.",
        },
        "Pressão de Mercado (CPI)": {
            "desc":        "Usa o Close Position Index (CPI) para medir pressão acumulada de compradores vs vendedores nas últimas 10 velas. CPI > 0.4 → CALL; < -0.4 → PUT.",
            "confluences": ["Volume Relativo (RVOL)", "Força de Volume (CPI)"],
            "filters":     ["📊 Backtest Pré-Voo"],
            "avoid":       "Menos confiável em ativos OTC onde volume é sintético.",
        },
        "Ondas Micro (Elliott 5)": {
            "desc":        "Detecta a estrutura de 5 ondas de Elliott em microescala. Onda 5 finalizada sinaliza fim do impulso e possível correção.",
            "confluences": ["RSI", "MACD", "Choppiness Index"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "📊 Backtest Pré-Voo"],
            "avoid":       "Padrão complexo, taxa de acerto depende muito do ativo e timeframe. Teste com backtest.",
        },
        "Âncora Psicológica (Price Magnet)": {
            "desc":        "Identifica níveis psicológicos redondos (ex: 1.1000, 1.2500). O preço tende a ser atraído de volta a esses níveis — entra na direção do retorno.",
            "confluences": ["Suporte e Resistência", "VWAP", "Zona de Valor"],
            "filters":     ["📊 Backtest Pré-Voo"],
            "avoid":       "Funciona melhor em pares Forex. Em OTC e índices sintéticos o efeito é mais fraco.",
        },
        "Surf da Tendência (Streak Pura 4)": {
            "desc":        "Continuação de tendência (não reversão). Exige um streak de EXATAMENTE 4 candles da mesma cor — nem 3 (cedo demais), nem 5+ (já poderia ser o meio de uma sequência de 8, ou seja, exaustão). ADX ≥ 20 confirma que é tendência real, não coincidência de cores. Entra NA MESMA direção do streak. Pensada para M5, mas funciona em qualquer timeframe.",
            "confluences": ["ADX", "RSI", "Suporte e Resistência"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "🕐 Multi-Timeframe (M1→M5)", "📊 Backtest Pré-Voo"],
            "avoid":       "RSI e Suporte/Resistência aqui são vetos leves (só bloqueiam em contradição clara), não confirmações obrigatórias — por design, para gerar mais sinais. Em OTC o comportamento é menos previsível que em Mercado Aberto: o gerador sintético do broker pode reverter justamente onde um padrão de continuação fica óbvio. Valide em demo por ativo antes de confiar (strategy_perf.json guarda o histórico) — não avalie com menos de ~20-30 sinais.",
        },
        "Estocástico (Cruzamento)": {
            "desc":        "Entra quando a linha K cruza a linha D fora das zonas extremas. K cruzando D para cima abaixo de 80 → CALL; para baixo acima de 20 → PUT.",
            "confluences": ["RSI", "Bollinger Bands", "PSAR"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "🕯️ Filtro Anti-Doji"],
            "avoid":       "Em tendência forte o Estocástico fica colado na zona extrema. Combine com filtro de tendência.",
        },
        "Parabolic SAR (Tendência)": {
            "desc":        "Usa o SAR parabólico como sinalizador de tendência. SAR abaixo do preço = tendência de alta → CALL; SAR acima = tendência de baixa → PUT.",
            "confluences": ["ADX", "EMA", "MACD"],
            "filters":     ["📉 Filtro Tendência (SMA 100)"],
            "avoid":       "O SAR gera falsos sinais em mercados laterais. Use ADX como confluência para confirmar tendência.",
        },
        "Ichimoku": {
            "desc":        "Entra quando o preço está acima da nuvem Kumo (CALL) ou abaixo (PUT). A nuvem filtra entradas em mercados sem direção.",
            "confluences": ["ADX", "MACD", "EMA"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "📊 Backtest Pré-Voo"],
            "avoid":       "Exige 78 velas mínimo. Evite entrar DENTRO da nuvem — sinal só quando preço está claramente fora.",
        },
        # ── 5 Novas Estratégias ────────────────────────────────────────────
        "Corpo no Extremo (Kangaroo)": {
            "desc":        "Analisa onde o CORPO da vela está posicionado dentro do range total (pavio a pavio). Corpo no terço inferior = compradores dominaram as mínimas → CALL. Corpo no terço superior = vendedores controlaram as máximas → PUT. Não usa cor nem tamanho — só a posição relativa.",
            "confluences": ["Suporte e Resistência", "VWAP", "Bollinger Bands"],
            "filters":     ["🕯️ Filtro Anti-Doji", "⚡ Anti-Spike (Range)"],
            "avoid":       "Dojis invalidam o padrão (corpo neutro = sem posição). Ative o Filtro Anti-Doji.",
        },
        "Pressão Acumulada (Score)": {
            "desc":        "Atribui pontuação às últimas 5 velas: +1 se fechou no terço superior do range (compradores), -1 se no terço inferior (vendedores). Score ≥ +3 → CALL; ≤ -3 → PUT. Diferente de Maioria: não analisa cor, analisa onde o fechamento ficou dentro de cada vela.",
            "confluences": ["RSI", "Estocástico", "Choppiness Index"],
            "filters":     ["⚖️ Equilíbrio de Velas", "📊 Backtest Pré-Voo"],
            "avoid":       "Menos eficaz quando as velas têm ranges muito pequenos (mercado morto). Use Filtro Anti-Spike.",
        },
        "Escada Reversa (Fade Out)": {
            "desc":        "Detecta 3 velas consecutivas na mesma direção com corpos ENCOLHENDO (B1 > B2 > B3). O movimento está perdendo força — entra na reversão. Diferente de Exaustão: não conta velas iguais, analisa o encolhimento progressivo do corpo.",
            "confluences": ["RSI", "MACD", "Volume Relativo (RVOL)"],
            "filters":     ["📊 Backtest Pré-Voo", "⚖️ Equilíbrio de Velas"],
            "avoid":       "Requer 3 velas com corpos progressivamente menores e distintos. Ineficaz em mercado já lateralizado.",
        },
        "Desequilíbrio 7-3 (Distorção)": {
            "desc":        "Nas últimas 10 velas (não precisam ser consecutivas), se 7 ou mais fecharam na mesma direção o mercado está distorcido e tende a reverter para o equilíbrio. Diferente de Exaustão (5 seguidas): aqui usa distribuição estatística.",
            "confluences": ["Choppiness Index", "RSI", "Bollinger Bands"],
            "filters":     ["📊 Backtest Pré-Voo"],
            "avoid":       "Em tendências muito fortes, 7-3 pode persistir longos períodos. Use com Filtro de Tendência para direcionar a reversão corretamente.",
        },
        "Dupla Sombra (Shadow Battle)": {
            "desc":        "Analisa a batalha de pavios nas últimas 2 velas. Se em ambas o pavio inferior > pavio superior = compradores defenderam as mínimas → CALL. Se em ambas pavio superior > inferior = vendedores pressionaram → PUT. Ignora completamente corpo e cor.",
            "confluences": ["Suporte e Resistência", "VWAP", "Keltner Channel"],
            "filters":     ["⚡ Anti-Spike (Range)", "🕯️ Filtro Anti-Doji"],
            "avoid":       "Velas doji (corpo quase zero) podem distorcer a análise de pavios. Ative sempre o Filtro Anti-Doji.",
        },
        "ATLAS OTC MATRIX": {
            "desc":        "Estratégia por score adaptativo para OTC. Combina continuação limpa, exaustão/reversão e risco de armadilha. Em vez de bloquear demais, soma pontos para CALL/PUT e desconta candle isca, alternância suja e pavios duplos.",
            "confluences": ["EMA", "RSI", "MACD", "ATR (Volatilidade)", "Pressão de Fechamento"],
            "filters":     ["💲 Payout Mínimo", "🛡️ ICO opcional", "🏆 Top Ativos da sessão", "⚡ Anti-Spike leve"],
            "avoid":       "Foi feita para trabalhar bem com ORION: deixe o Orion escolher bons ativos e a ATLAS escolher o momento. Se ficar agressiva demais, aumente filtros externos como ICO ou score de qualidade.",
        },
        # ── PRISMA — Regime Adaptativo Multi-Camada ───────────────────────
        "PRISMA (Regime Adaptativo Multi-Camada)": {
            "desc":        "Diferente das demais estratégias, que aplicam SEMPRE a mesma lógica, o PRISMA primeiro diagnostica o regime do mercado via Choppiness Index e só então escolhe a lógica: em tendência limpa (CI<38.2) exige correlação de Pearson forte (|r|>0.65) + preço do lado certo do VWAP e entra na CONTINUAÇÃO; em mercado lateral (CI>61.8) usa a Value Area como zona de equilíbrio e só opera fade quando o preço estoura a borda E o Close Position Index confirma rejeição recente. Na zona cinzenta (38.2–61.8) fica deliberadamente mudo — não força sinal em regime ambíguo.",
            "confluences": ["Choppiness Index", "Pearson Correlation", "VWAP", "Zona de Valor", "Pressão de Fechamento"],
            "filters":     ["🧭 Diagnóstico de Regime", "📐 Linearidade da Tendência", "⚖️ Ancora VWAP", "🚫 Mudo em Zona Indefinida"],
            "avoid":       "Frequência de sinal naturalmente baixa — é proposital: prefere não operar a operar no regime errado. Não é uma estratégia 'mágica' nem garante winrate acima do payout; teste sempre primeiro no Catalogador/backtest e em conta demo antes de qualquer saldo real. Janela mínima: 35 candles.",
        },
        # ── Fluxo de Velas — Leitura de Força Maior x Força Atual ─────────────
        "Fluxo de Velas (Força Maior x Força Atual)": {
            "desc":        "Lê a força dominante (macro) numa janela grande de velas ANTES do possível rompimento, exige uma correção real contra essa força (pelo menos uma vela oposta na janela micro) e só entra quando a vela de rompimento tem cor a favor da força maior, corpo robusto (filtra pavio/armadilha) e rompe de fato o extremo formado durante a correção. Depois ainda exige N velas de confirmação continuando o fluxo antes de disparar o sinal — filtra 'fakeouts' que rompem e voltam na hora.",
            "confluences": ["ADX", "Suporte e Resistência", "Rompimento de Faixa Recente (Breakout de Range)", "Vela de Momentum"],
            "filters":     ["📏 Dominância Macro Mínima", "📐 Corpo Mínimo de Rompimento", "🔁 Velas de Confirmação"],
            "avoid":       "Precisa de janela grande de histórico (macro_window + zone_window + confirm_candles + 2, default ~45 candles) — não roda bem em timeframes muito curtos ou ativos com pouco histórico disponível. Em mercado muito lateral, a 'força maior' pode não ficar clara e a estratégia fica sem sinal com frequência. Parâmetros configuráveis (prefixo fluxo_velas_): macro_window (30), micro_window (3), zone_window (12), dominance_min (0.62), body_ratio_min (0.45), confirm_candles (1).",
        },
        # ── Exaustão Estatística — Fade do Spike Sintético (OTC) ──────────────
        "Exaustão Estatística (Fade do Spike Sintético)": {
            "desc":        "Estratégia oposta ao Fluxo de Velas: em vez de seguir rompimento, aposta CONTRA um spike estatisticamente fora do padrão. Parte da hipótese de que candles OTC são gerados algoritmicamente (não são liquidez real) e tendem a reverter à média após um movimento anômalo. Exige que o range da vela candidata tenha z-score alto frente à média/desvio das últimas velas E rejeição clara por pavio (pavio dominante de um lado). Só não fada se houver uma tendência macro real e forte na mesma direção do spike (aí trata como continuação, não exaustão).",
            "confluences": ["Z-Score de Preço (Exaustão Estatística)", "Bollinger Bands", "RSI", "Padrão de Engolfo (Confirmação de Reversão)"],
            "filters":     ["📊 Z-Score Mínimo do Spike", "🕯️ Pavio de Rejeição Mínimo", "📉 Filtro de Tendência Macro"],
            "avoid":       "Pensada originalmente para OTC (mercado sintético) — a hipótese de reversão à média é mais fraca em mercado Aberto com liquidez real, onde spikes podem ser movimento genuíno. Frequência de sinal depende de quão comum é o ativo gerar spikes na janela configurada. Parâmetros configuráveis (prefixo exaustao_stat_): window (20), zscore_min (1.8), wick_ratio_min (0.45), macro_window (20), macro_dominance_max (0.65), confirm_candles (1).",
        },
        # ── Pullback de Zona — Rompimento + Retest ────────────────────────────
        "Pullback de Zona (Rompimento + Retest)": {
            "desc":        "Setup clássico de rompimento + retest (pullback), sem martingale embutido — o stake é decidido só pelo seu gerenciamento escolhido. Procura, nas últimas velas, um ROMPIMENTO válido (cor a favor da direção, corpo robusto, fecha além da zona mínima/máxima formada antes dele). Depois espera a vela ATUAL tocar de volta na linha da zona rompida pelo pavio, mas fechar mantendo-se além da zona — isso confirma que o rompimento foi defendido (retest bem-sucedido), não uma reversão de verdade.",
            "confluences": ["Rompimento de Faixa Recente (Breakout de Range)", "Suporte e Resistência", "Donchian", "Vela de Momentum"],
            "filters":     ["📐 Corpo Mínimo de Rompimento", "⏳ Janela Máxima de Espera do Pullback", "🎯 Tolerância de Toque na Zona"],
            "avoid":       "Se o pullback demorar mais que max_wait velas após o rompimento, o setup expira e não gera sinal — em mercados que rompem e só corrigem muito depois, a estratégia perde a janela. Sensível ao tamanho da zona (zone_window): janelas muito curtas geram zonas instáveis, janelas muito longas atrasam a detecção do rompimento. Parâmetros configuráveis (prefixo pullback_zona_): zone_window (12), breakout_body_min (0.45), max_wait (6), touch_tolerance (0.0).",
        },
        # ── Perda de Fluidez — M15 (macro) x M1 (micro) ───────────────────────
        "Perda de Fluidez (M15 x M1)": {
            "desc":        "Estratégia multi-timeframe baseada em vídeo (lógica 'Semanal x Diário' adaptada para M15 x M1). Bloco A: só opera na direção em que o M15 está em tendência forte (Close > EMA9 > EMA21 > EMA50, ou o espelho para baixa) — bloqueia o lado contrário por completo. Bloco B: espera o M1 'perder fluidez' contra essa tendência (fecha vela abaixo/acima da própria EMA21) bem encostado (margem configurável) na EMA9 ou EMA21 do M15 — o ponto de encontro entre os dois tempos gráficos, onde a média maior deveria segurar o preço como suporte/resistência. Bloco C: só dispara quando o M1 fecha cruzando de volta a favor da tendência macro (cruza a EMA9 do M1). IMPORTANTE: a expiração recomendada é 5 minutos (ou o fechamento da vela M15 atual) — a estratégia foi pensada para dar 'espaço' ao M15 puxar o preço de volta, 1 minuto tende a ser curto demais.",
            "confluences": ["EMA", "EMA Slope (Direção da Média)", "Consistência Direcional", "ADX"],
            "filters":     ["📈 Tendência Macro M15 Obrigatória", "📉 Perda de Fluidez M1", "🎯 Margem de Proximidade M15"],
            "avoid":       "Depende de conseguir buscar velas M15 do ativo em tempo real (cache de 60s) — sem asset informado ou sem resposta da API, não gera sinal (fail-closed, diferente de outros filtros M15 que são só veto leve). Como exige tendência macro FORTE no M15 (as 3 EMAs alinhadas), a frequência de sinal é naturalmente baixa — não é uma estratégia de alto volume. Use expiração de 5 minutos, não 1 minuto. Parâmetro configurável: perda_fluidez_margin_pct (0.05, ou seja 0.05% do preço).",
        },
        # ── Suporte e Resistência — Reversão + Rompimento ─────────────────────
        "Suporte e Resistência (Reversão + Rompimento)": {
            "desc":        "Mapeia níveis de suporte/resistência por pivôs (janela de 80 velas, confirmação de 3 velas de cada lado — pivôs mais significativos, menos ruído). A zona de proximidade do nível é baseada em ATR, não em % fixo, então se adapta à volatilidade de cada ativo/timeframe. Quando o preço entra na zona de um nível, a estratégia decide sozinha entre as duas leituras possíveis: ROMPIMENTO (candle fecha além do nível com corpo forte, ≥55% do range → sinal a favor da quebra) ou REVERSÃO (candle toca o nível com pavio mas fecha de volta pro lado de dentro, corpo ≥35% → sinal contra a quebra). Candle indeciso (doji) no meio do canal não gera sinal. Filtro final: RSI não pode estar muito esticado contra o sinal (>82 pra CALL, <18 pra PUT), pra evitar comprar no topo/vender no fundo bem na hora em que o nível já está virando.",
            "confluences": ["ATR (Volatilidade)", "RSI", "Donchian", "Keltner Channel", "Choppiness Index"],
            "filters":     ["📉 Filtro Tendência (SMA 100)", "🕐 Multi-Timeframe (M1→M5)", "📊 Backtest Pré-Voo"],
            "avoid":       "Exige mínimo de 85 velas (lookback de 80 + margem) — o robô busca 150 sempre que essa estratégia está selecionada, então não precisa mexer em 'qnt_velas' manualmente. Em mercado muito lateral e apertado, rompimento e reversão podem ficar próximos demais e gerar sinais conflitantes de um candle pro outro — combine com Filtro de Tendência se notar isso. Ainda não tem histórico real de operação: rode em conta demo antes de ir pra real.",
        },
        "Reversão MAGNATA (S/R + Bollinger)": {
            "desc":        "Reversão por exaustão (baseada em vídeo do canal MAGNATA TRADER): entra na PRÓXIMA vela quando o candle atual rompe, ao MESMO TEMPO, um nível de suporte/resistência (pivôs, janela de 60 velas) E a banda de Bollinger correspondente (período 20, desvio 2). CALL: vela vermelha fecha abaixo do suporte e na/abaixo da banda inferior. PUT: vela verde fecha acima da resistência e na/acima da banda superior. Confirmação extra fiel ao vídeo: só entra se aquele MESMO nível já tiver mostrado, em algum toque anterior (últimas 30 velas), um 'rompimento falso' — preço tocou e fechou de volta pro lado de dentro. Sem esse histórico de reação no nível, o sinal é descartado. Filtro de tendência (v2): ADX >= 25 bloqueia o sinal nos dois lados — tendência forte demais para uma aposta de reversão funcionar bem.",
            "confluences": ["Bollinger Bands", "Suporte e Resistência", "ADX", "RSI", "ATR (Volatilidade)"],
            "filters":     ["📉 Filtro ADX Interno (>=25 bloqueia)", "📊 Backtest Pré-Voo", "🕯️ Bloquear se houver Dojis"],
            "avoid":       "Exige mínimo de 93 velas (lookback de 60 + histórico de 30 + margem) — o robô busca 150 sempre que essa estratégia está selecionada. A exigência de 'rompimento falso' prévio no nível + o filtro de ADX deixam o sinal mais raro e seletivo — se ver poucas entradas, é esperado, não é bug. Log real (v1, sem filtro de ADX): M5 0/4 (0%), M1 7/7 (50%, abaixo do breakeven de ~53,8% com payout 85%) — o filtro de ADX foi adicionado justamente por causa dessa performance, pra evitar entrar contra tendências fortes. Ainda não tem histórico real de operação COM o filtro: valide com Backtest Pré-Voo e rode em conta demo antes de ir pra real.",
        },
        "Setup Primeiro Movimento": {
            "desc":        "Adaptada de vídeo (Setup Primeiro Movimento, 09:38): detecta um GAP de abertura (alta ou baixa) seguido de uma LATERALIDADE — consolidação de 4 velas mínimo após o gap (8 velas em ativos sem gap claro, como OTC sintético/Forex, que roda 24/7 sem abertura de pregão). Essa lateralidade define a máxima/mínima da estrutura. A entrada dispara quando um candle fecha além dessa máxima/mínima, com folga de pelo menos 20% do ATR(21, média aritmética simples) além do nível — 'respiro' que confirma força real de rompimento, não um toque marginal. Quando há gap, só entra A FAVOR da direção do gap (CALL em gap de alta, PUT em gap de baixa) — rompimento contra o gap é descartado. IMPORTANTE: o vídeo original é para day trade com posição real (stop pela volatilidade, realização de 50% do risco na parcial, break-even, condução com indicador High Low(3)). Nada disso existe numa opção binária de prazo fixo — só o GATILHO DE ENTRADA (gap + lateralidade + rompimento) foi implementado; a parte de gestão de posição do vídeo foi intencionalmente omitida por incompatibilidade estrutural com binárias.",
            "confluences": ["ATR (Volatilidade)", "Rompimento de Faixa Recente (Breakout de Range)", "Consistência Direcional"],
            "filters":     ["📊 Backtest Pré-Voo", "📐 Corpo Mínimo (implícito via respiro de ATR)"],
            "avoid":       "Exige mínimo de 32 velas (ATR de 21 períodos + lateralidade de até 8 + margem). A detecção de gap usa um limiar de 30% do ATR — em ativos de baixa volatilidade momentânea, esse limiar fica pequeno em valor absoluto e pode ocasionalmente identificar um 'gap' onde só houve ruído normal (o veto de 'rompimento contra o gap' cobre parte desse risco, mas não elimina totalmente). Estratégia de CONTINUAÇÃO/tendência (não de reversão) — em mercado sem tendência clara e sem gaps reais, tende a operar pouco, já que cai no modo de lateralidade mínima de 8 velas sem viés de direção. Sem histórico real de operação: rode em conta demo antes de ir pra real.",
        },
        "Tripla Confluência (Bollinger + RSI + MFI)": {
            "desc":        "Adaptada de vídeo de tripla confluência (M1/expiração 1min no original): usa Bandas de Bollinger padrão (20, desvio 2), RSI(4) e MFI(4), ambos os osciladores com níveis de sobrecompra/sobrevenda em 80/20. Vela de ALERTA: fecha rompendo a banda superior ou inferior E, no mesmo fechamento, RSI(4) e MFI(4) tocam o extremo (>=80 topo, <=20 fundo) do MESMO lado — os 3 indicadores precisam concordar ao mesmo tempo. Depois disso, exige uma vela de CONFIRMAÇÃO fechando na cor OPOSTA ao movimento que gerou o extremo (rejeição real, não continuação) — só então entra, na abertura da vela seguinte, a favor da reversão (CALL após alerta de fundo, PUT após alerta de topo). Estratégia de REVERSÃO/mean-reversion clássica: aposta que o extremo esticado nos 3 indicadores não sustenta.",
            "confluences": ["ATR (Volatilidade)", "Suporte e Resistência"],
            "filters":     ["📊 Backtest Pré-Voo", "🕯️ Bloquear se houver Dojis"],
            "avoid":       "Exige mínimo de 25 velas (Bollinger de 20 períodos + vela de alerta + vela de confirmação + margem). Como é estratégia de REVERSÃO, NÃO combine com confluências de tendência (Consistência Direcional, Heikin-Ashi, EMA Slope) — elas exigem o mercado já andando na direção do sinal, o que contradiz a lógica de reversão desta estratégia e tende a vetar a maioria dos sinais válidos. Como todo mean-reversion, tende a sofrer em tendências fortes e sustentadas (o extremo nas bandas/osciladores pode continuar em vez de reverter) — considere um filtro de ADX baixo se notar isso. Sem histórico real de operação: rode em conta demo antes de ir pra real.",
        },
        "Bollinger 3 Desvios (Exaustão + Price Action)": {
            "desc":        "Adaptada de vídeo de reversão à média com Bollinger Bands em 3 desvios padrão (em vez dos 2 de fábrica) — filtra ruído e só reage a exageros estatísticos raros de verdade. Vela de EXAUSTÃO: fecha INTEIRAMENTE fora da banda (o CLOSE, não um pavio de passagem tocando/violando) — abaixo da inferior (venda exagerada) ou acima da superior (compra exagerada). Depois disso, exige uma vela de CONFIRMAÇÃO de price action na vela seguinte: martelo/pin bar (pavio longo do lado oposto ao exagero, quase sem pavio do outro lado) OU uma vela de corpo forte (>=60% do range) já fechando na direção da reversão. O vídeo é enfático: o fechamento fora da banda sozinho NUNCA é sinal suficiente — precisa da reação visual de compradores/vendedores. Entra na abertura da vela seguinte à confirmação.",
            "confluences": ["ATR (Volatilidade)", "RSI Extremo"],
            "filters":     ["📊 Backtest Pré-Voo"],
            "avoid":       "Exige mínimo de 25 velas (Bollinger de 20 períodos + vela de exaustão + vela de confirmação + margem). Por usar 3 desvios padrão (banda bem mais larga que os 2 padrão), é naturalmente mais RARA e seletiva que qualquer outra estratégia de Bollinger deste robô — se ver poucas entradas, é esperado, é assim que o vídeo pede pra ser. Estratégia de REVERSÃO: não combine com confluências de tendência (Consistência Direcional, Heikin-Ashi, EMA Slope), que exigem o mercado já a favor do sinal e contradizem a lógica de exaustão. Sem histórico real de operação: rode em conta demo antes de ir pra real.",
        },
        "T5 (Martelo/Estrela Cadente + SMA50)": {
            "desc":        "Estratégia T5 Berman: martelo/estrela cadente com filtro de tendência via SMA50 (mesmo esquema nativo dos indicadores de padrão de velas do TradingView) + gatilho de 'cor oposta da vela seguinte ao sinal'. Vela de SINAL (penúltima): precisa ser Martelo (pavio inferior >= 2x o corpo, pavio superior curto, corpo pequeno no topo) — só válido se o fechamento estiver ABAIXO da SMA50 (tendência de baixa) — ou Estrela Cadente (espelho, pavio superior longo) — só válida se estiver ACIMA da SMA50 (tendência de alta). A cor da vela de sinal não importa, só a forma. Vela de REFERÊNCIA (a mais recente já fechada): dita a direção pela cor OPOSTA — fechou verde → PUT (aposta que a próxima fecha vermelha); fechou vermelha → CALL. Doji na vela de referência (corpo < 10% do range) aborta a entrada.",
            "confluences": ["SMA", "Fractais", "Padrão de Engolfo (Confirmação de Reversão)"],
            "filters":     ["🕯️ Bloquear se houver Dojis (nativo da estratégia)", "📊 Backtest Pré-Voo"],
            "avoid":       "Exige mínimo de 55 velas (SMA50 + vela de sinal + vela de referência + margem) — o robô busca 150 sempre que essa estratégia está selecionada. Os limiares de Martelo/Estrela Cadente (pavio >= 2x corpo, corpo <= 35% do range) são uma aproximação da detecção nativa do TradingView — podem não bater 100% com o desenho visual do indicador original. O vídeo original limita a até 2 gales (3 posições); seu robô usa a matemática de gerenciamento configurada nas outras abas, que pode cobrir mais níveis — ainda não tem histórico real de operação: valide com Backtest Pré-Voo e rode em conta demo antes de ir pra real.",
        },
        # ── OTR — Onda + Retângulo + Risco (canal Paulinho Lima) ───────────────
        "OTR (Onda-Zona Dow — Paulinho Lima)": {
            "desc":        "Fórmula OTR do canal Paulinho Lima (Teoria de Dow + leitura pura de Price Action), adaptada de Day Trade (Mini Índice/Mini Dólar) pra opções binárias. ONDE: desenha um retângulo (mínima/máxima) com as velas anteriores à janela de busca — topo = zona de venda, fundo = zona de compra, meio = proibido operar. QUANDO: dentro da janela de busca, acha a Onda 1 (impulso saindo perto da borda do retângulo, nunca do meio) e exige que a Onda 2 (correção seguinte) NÃO rompa o extremo da Onda 1 — sinal de que compradores/vendedores perderam força. GATILHO: Upbar (compra) ou Downbar (venda) — a vela mais recente precisa ter máxima E mínima além da vela anterior, confirmando a retomada pra 'surfar' a Onda 3. RISCO/RETORNO: como opções binárias têm payout fixo (sem stop parcial em pontos), o pilar de R:R mínimo 2:1 do vídeo vira um filtro de qualidade — só aceita a Onda 1 se o impulso for grande o bastante (% configurável da altura do retângulo).",
            "confluences": ["Suporte e Resistência", "Estrutura de Mercado (Topos e Fundos)", "Fractais", "Vela de Momentum"],
            "filters":     ["📐 Zona de Borda (nunca no meio do retângulo)", "📏 Impulso Mínimo da Onda 1 (proxy de R:R)", "⏳ Janela Máxima da Onda 2", "📊 Backtest Pré-Voo"],
            "avoid":       "Exige mínimo de 57 velas (zone_window 40 + search_window 15 + margem) — o robô busca 150 sempre que essa estratégia está selecionada. O vídeo original é pensado pra Day Trade com alvo longo (Mini Índice/Mini Dólar, stop físico em pontos) — aqui a gestão de stake/stop segue 100% o gerenciamento que você já escolheu nas outras abas (Masaniello/Soros/etc), não o stop em pontos do vídeo. Em mercado muito lateral (sem retângulo bem definido) ou sem Onda 2 clara, a estratégia fica bastante seletiva e pode passar longos períodos sem sinal — isso é esperado, não é bug. Parâmetros configuráveis (prefixo otr_): zone_window (40), search_window (15), edge_zone_pct (0.30), wave1_min_pct (0.25), max_wave2_len (8). Ainda não tem histórico real de operação: valide com Backtest Pré-Voo e rode em conta demo antes de ir pra real.",
        },
        # ── HYDRA OTC — Anti-Armadilha ────────────────────────────────────
        "HYDRA OTC (Anti-Armadilha)": {
            "desc":        "Estratégia anti-armadilha em 8 camadas para mercados OTC. (1) Exige payout mínimo de 80% para garantir vantagem matemática (winrate de equilíbrio = 1/(1+payout)). (2) Detecta o regime do mercado: tendência, reversão, lateral ou caos — não opera em CAOS. (3) Calcula score CALL vs PUT via 8 features ponderadas (alinhamento de EMAs 3/13/50, posição vs EMA13, RSI sensível ao regime, força do corpo da vela, pavios direcionais, momentum de 4 candles, bias do regime e distribuição das últimas 5 velas). (4) Aplica margem de segurança de 5% sobre o winrate de equilíbrio. (5) Bloqueia zonas sujas (pavios dos 2 lados, dojis, velas explosivas, mercado morto). (6) Confirmação técnica direcional pós-score. (7) Cooldown automático após 3 losses consecutivos (detector de mudança de algoritmo). (8) Filosofia: entrar menos, mas entrar melhor.",
            "confluences": ["EMA", "RSI", "ADX", "Bollinger Bands", "Volatilidade Adaptativa"],
            "filters":     ["💲 Payout Mínimo (80%+)", "📉 Filtro Tendência (SMA 100)", "⚡ Anti-Spike (Range)", "🕯️ Filtro Anti-Doji"],
            "avoid":       "Frequência intencionalmente baixa — espera confluência forte. Em mercados muito laterais ou caóticos pode ficar muitos minutos sem sinal. Não confunda 'sem sinal' com 'estratégia quebrada'. Parâmetros configuráveis no running_config: hydra_otc_min_payout (80), hydra_otc_safety_margin (5), hydra_otc_block_lateral (False), hydra_otc_max_loss_streak (3), hydra_otc_cooldown_min (5).",
        },
        # ── HYDRA OTC V2 — Anti-Manipulação por Sobrevivência ─────────────
        "HYDRA OTC V2 (Anti-Manipulação)": {
            "desc":        "Evolução da V1 com 8 upgrades. (1) Quarentena por ativo — memória independente. (2) Radar de hostilidade OTC (NORMAL/SUSPEITO/HOSTIL/PROIBIDO). (3) Score dinâmico — margem cresce com hostilidade, payout baixo, losses, WR ruim. (4) SHADOW MODE com 2 modos: 'confirmativo' (NOVO, recomendado) — virtual ganha valida ativo+direção por 5min, próximo sinal mesma direção entra REAL; 'anti_armadilha' (legado, defensivo) — só entra real se virtual perder primeiro. (5) Detector win-virtual / loss-real para armadilha de execução. (6) Logs detalhados anti-spam. (7) Painel HYDRA na UI via hydra_v2_status. (8) Ranking probatório por ativo. Filosofia: usar virtual como PROVA DE FORÇA, não como descarte.",
            "confluences": ["Regime de Volatilidade (VIX-like)", "Pressão de Fechamento", "Volume Relativo (RVOL)", "EMA", "RSI"],
            "filters":     ["💲 Payout Mínimo (85%+)", "📉 Filtro Tendência (SMA 100)", "⚡ Anti-Spike (Range)", "🕯️ Filtro Anti-Doji"],
            "avoid":       "MODO PADRÃO AGORA = 'confirmativo' (entra após shadow ganhar). Se quiser o comportamento defensivo antigo, mude Modo Shadow para 'anti_armadilha'. Para primeiro teste, deixe Gerenciamento = 'Mão Fixa'. Se estiver entrando demais, aumente hydra_v2_safety_margin para 9 ou aumente Score mín. s/Shadow para 85. Parâmetros: hydra_v2_min_payout (85), hydra_v2_safety_margin (7), hydra_v2_validation_window_min (5), hydra_v2_shadow_loss_block_min (10), hydra_v2_shadow_mode (confirmativo|anti_armadilha|anti_armadilha_conservador), hydra_v2_asset_max_loss_streak (3), hydra_v2_quarantine_min (20), max_assets_per_scan (25), hydra_v2_min_score_no_shadow (80), hydra_v2_global_guard_enabled.",
        },
        # ── HYDRA OTC V3 — IA Anti-Algoritmo ─────────────────────────────
        "HYDRA OTC V3 (IA Anti-Algoritmo)": {
            "desc":        "IA pensante com 5 camadas de inteligência sobre a base V2. (1) DETECTOR DE PERSONALIDADE: classifica o regime OTC em 8 tipos — tendência limpa, tendência armadilha, lateral assassina, reversão programada, pullback manipulador, candle isca, mercado morto, spike turbo — antes de pensar em CALL/PUT. (2) INTENÇÃO DO CANDLE: interpreta o candle como 'força real', 'isca', 'absorção', 'exaustão' ou 'neutro'. (3) RISCO DE ARMADILHA: score 0-100 combinando personalidade + intenção + memória + loss streak. (4) SCORE ADAPTATIVO: pesos dos indicadores mudam conforme a personalidade (EMA vale mais em tendência limpa; rejeição vale mais em lateral; reversão vale mais em sequência longa). (5) TRIBUNAL DE 7 JUÍZES: payout, personalidade, intenção, score adaptativo, risco, memória de personalidade e margem matemática votam — maioria decide. (6) MEMÓRIA POR PERSONALIDADE: aprende qual regime funciona bem em cada ativo. Filosofia: não perguntar 'é CALL ou PUT?' — perguntar 'qual personagem o mercado OTC está interpretando agora?'",
            "confluences": ["Regime de Volatilidade (VIX-like)", "EMA", "Vela de Momentum", "Estrutura de Mercado (Topos e Fundos)"],
            "filters":     ["💲 Payout Mínimo (82%+)", "🎭 Personalidade OTC", "🕯️ Intenção do Candle", "⚠️ Risco de Armadilha", "⚖️ Tribunal de 7 Juízes"],
            "avoid":       "SEM Shadow Mode — confia no detector de personalidade + score adaptativo. Parâmetros recomendados: hydra_v3_min_payout (82), hydra_v3_safety_margin (8), hydra_v3_min_score (60), hydra_v3_max_trap_risk (80), hydra_v3_min_persona_wr (0 para começar). A memória de personalidade por ativo começa a fazer efeito após ~5 operações por regime. V2 permanece disponível como backup.",
        },
    }
    def _on_sw_toggle(self, *_):
        """Mostra/esconde o corpo do painel de Troca de Estratégia."""
        try:
            if self.use_strategy_switch.get():
                self.f_sw_body.grid()
            else:
                self.f_sw_body.grid_remove()
        except Exception:
            pass

    def _on_adaptive_sw_toggle(self, *_):
        """Mostra/esconde o corpo do painel Stop Win Adaptativo."""
        try:
            if self.use_adaptive_stop_win.get():
                self.f_adpsw_body.pack(fill="x", pady=(4, 0))
            else:
                self.f_adpsw_body.pack_forget()
        except Exception:
            pass

    def _on_ico_toggle(self, *_):
        """Mostra/esconde o painel de configuração do ICO."""
        try:
            if self.use_otc_ico.get():
                self.f_ico_body.pack(fill="x", pady=(4, 0))
            else:
                self.f_ico_body.pack_forget()
        except Exception:
            pass

    def _on_desvio_preco_toggle(self, *_):
        """Mostra/esconde o painel de configuração do Filtro de Desvio de Preço."""
        try:
            if self.filtrar_desvio_preco.get():
                self.f_desvio_body.pack(fill="x", pady=(4, 0))
            else:
                self.f_desvio_body.pack_forget()
        except Exception:
            pass

    def _build_ai_providers_chain(self):
        """Monta a lista ordenada (Groq → Gemini → Z.ai) de provedores de IA
        marcados/habilitados com API key preenchida. Um provedor marcado mas
        sem chave é ignorado (não faz sentido tentar sem credencial) — o
        usuário ainda vê a checkbox marcada, mas ela só entra na cadeia
        quando também tiver a key.

        Cada provedor pode ter uma 2ª chave (opcional) — usada como
        FALLBACK IMEDIATO da mesma conta/modelo se a 1ª cair (cota
        esgotada, rate-limit, chave revogada etc.), antes de passar pro
        próximo provedor da cadeia. O backend já trata cada item da lista
        de forma independente (cooldown rastreado por provider+chave),
        então bastam duas entradas do mesmo "provider" aqui."""
        chain = []
        if getattr(self, "ai_groq_enabled", None) and self.ai_groq_enabled.get():
            _model = (getattr(self, "combo_ai_model", None) and self.combo_ai_model.get()) \
                or "openai/gpt-oss-20b"
            key = (getattr(self, "entry_ai_api_key", None) and self.entry_ai_api_key.get().strip()) or ""
            if key:
                chain.append({"provider": "groq", "model": _model, "api_key": key})
            key2 = (getattr(self, "entry_ai_api_key_2", None)
                    and self.entry_ai_api_key_2.get().strip()) or ""
            if key2:
                chain.append({"provider": "groq", "model": _model, "api_key": key2})
        if getattr(self, "ai_gemini_enabled", None) and self.ai_gemini_enabled.get():
            key = (getattr(self, "entry_ai_gemini_api_key", None)
                   and self.entry_ai_gemini_api_key.get().strip()) or ""
            if key:
                chain.append({"provider": "gemini", "model": "gemini-flash-lite-latest", "api_key": key})
            key2 = (getattr(self, "entry_ai_gemini_api_key_2", None)
                    and self.entry_ai_gemini_api_key_2.get().strip()) or ""
            if key2:
                chain.append({"provider": "gemini", "model": "gemini-flash-lite-latest", "api_key": key2})
        if getattr(self, "ai_zai_enabled", None) and self.ai_zai_enabled.get():
            _zmodel = (getattr(self, "combo_ai_zai_model", None) and self.combo_ai_zai_model.get()) \
                or "glm-4.5-flash"
            key = (getattr(self, "entry_ai_zai_api_key", None)
                   and self.entry_ai_zai_api_key.get().strip()) or ""
            if key:
                chain.append({"provider": "zai", "model": _zmodel, "api_key": key})
            key2 = (getattr(self, "entry_ai_zai_api_key_2", None)
                    and self.entry_ai_zai_api_key_2.get().strip()) or ""
            if key2:
                chain.append({"provider": "zai", "model": _zmodel, "api_key": key2})
        return chain

    def _ai_providers_chain_legacy_field(self, field, default):
        """Espelha o 1º item da cadeia atual nos campos legados de config
        (ai_provider/ai_model/ai_api_key) — só por compatibilidade retroativa
        com telas/telemetria antigas que ainda leem esses campos soltos."""
        chain = self._build_ai_providers_chain()
        if chain:
            return chain[0].get(field, default)
        return default

    def _open_ai_stats_window(self):
        """Abre a janela do placar de assertividade das IAs (Auto IA) e pede
        os dados atuais ao engine. A janela fica guardada em
        self._ai_stats_win pra _on_ai_stats saber se deve atualizá-la."""
        c = self.colors
        win = tk.Toplevel(self.root)
        win.title("📊 Placar das IAs — Auto IA")
        win.geometry("560x460")
        win.configure(bg=c.get("bg_main", "#1e1e2e"))
        self._ai_stats_win = win

        header = tk.Frame(win, bg=c.get("bg_main", "#1e1e2e"))
        header.pack(fill="x", padx=12, pady=(10, 4))
        tk.Label(header, text="🕵️ Placar de assertividade por IA", bg=c.get("bg_main"),
                 fg=c.get("text_main"), font=("Segoe UI", 12, "bold")).pack(side="left")
        ttk.Button(header, text="🔄 Atualizar",
                   command=self._request_ai_stats).pack(side="right")
        ttk.Button(header, text="🗑️ Resetar dados",
                   command=self._confirm_reset_ai_stats).pack(side="right", padx=(0, 6))

        body = tk.Frame(win, bg=c.get("bg_card", "#26263a"))
        body.pack(fill="both", expand=True, padx=12, pady=(4, 10))

        txt = tk.Text(body, bg=c.get("bg_card", "#26263a"), fg=c.get("text_main", "#e0e0e0"),
                       font=("Consolas", 10), relief="flat", wrap="word", state="disabled")
        txt.pack(fill="both", expand=True, side="left")
        scroll = ttk.Scrollbar(body, orient="vertical", command=txt.yview)
        scroll.pack(side="right", fill="y")
        txt.configure(yscrollcommand=scroll.set)
        self._ai_stats_text_widget = txt

        self._set_ai_stats_text(
            "Carregando placar...\n\n"
            "Se ainda não houver dados, ative 'Auto IA (Sombra)' com 2+ "
            "provedores de IA configurados e aguarde os primeiros sinais "
            "serem resolvidos (a IA precisa da vela fechar pra saber se "
            "teria dado WIN ou LOSS).")
        self._request_ai_stats()

    def _request_ai_stats(self):
        """Pede ao engine o placar atual do Auto IA."""
        self._send_cmd({"cmd": "GET_AI_STATS", "req_id": "ai_stats_panel"})

    def _confirm_reset_ai_stats(self):
        """Pede confirmação antes de resetar o placar/histórico do Auto IA
        — ação destrutiva e irreversível (apaga tudo em memória e em disco)."""
        if messagebox.askyesno(
                "Resetar dados do Auto IA",
                "Isso vai APAGAR PERMANENTEMENTE todo o placar de "
                "assertividade e o histórico de sinais do Auto IA "
                "(reais e sombra), inclusive a quebra por faixa de "
                "confiança acumulada até agora.\n\n"
                "Essa ação não pode ser desfeita. Deseja continuar?",
                icon="warning"):
            self._set_ai_stats_text("Resetando...")
            self._send_cmd({"cmd": "RESET_AI_STATS", "req_id": "ai_stats_panel"})

    def _set_ai_stats_text(self, text):
        widget = getattr(self, "_ai_stats_text_widget", None)
        if not widget:
            return
        try:
            widget.configure(state="normal")
            widget.delete("1.0", tk.END)
            widget.insert(tk.END, text)
            widget.configure(state="disabled")
        except Exception:
            pass

    def _on_ai_stats(self, msg):
        """Recebe o placar do Auto IA vindo do engine (resposta a
        GET_AI_STATS) e atualiza a janela, se estiver aberta."""
        win = getattr(self, "_ai_stats_win", None)
        if not win or not win.winfo_exists():
            return  # janela foi fechada — ignora a resposta

        stats = msg.get("stats") or {}
        if not stats:
            self._set_ai_stats_text(
                "Ainda não há sinais resolvidos.\n\n"
                "Ative 'Auto IA (Sombra)' com 2+ provedores de IA "
                "configurados (API key + toggle ligados) e aguarde o robô "
                "operar — cada sinal só é contabilizado depois que a vela "
                "correspondente fecha.")
            return

        linhas = []
        ordenado = sorted(stats.items(), key=lambda kv: -kv[1].get("total", 0))
        for prov, s in ordenado:
            total = s.get("total", 0)
            if total == 0:
                continue
            acc = s.get("acertos", 0) / total * 100
            linhas.append(f"■ {prov} — {acc:.1f}% de assertividade ({total} sinais)")
            linhas.append(f"    ✅ Aprovou e deu WIN:  {s.get('tp', 0)}")
            linhas.append(f"    ❌ Aprovou e deu LOSS: {s.get('fp', 0)}")
            linhas.append(f"    🛡️ Bloqueou e daria LOSS (acerto):  {s.get('tn', 0)}")
            linhas.append(f"    ⚠️ Bloqueou e daria WIN (oportunidade perdida): {s.get('fn', 0)}")
            by_conf = s.get("by_conf") or {}
            if by_conf:
                linhas.append("    📊 Por faixa de confiança (só aprovadas):")
                for bucket in sorted(by_conf.keys(), key=lambda k: int(k.split("-")[0])):
                    b = by_conf[bucket]
                    b_total = b.get("win", 0) + b.get("loss", 0)
                    b_acc = (b.get("win", 0) / b_total * 100) if b_total else 0.0
                    linhas.append(
                        f"        {bucket}%: {b.get('win', 0)}W x {b.get('loss', 0)}L "
                        f"({b_acc:.0f}% acerto)")
            linhas.append("")
        linhas.append(
            "💡 Assertividade = decisões (aprovar/bloquear) que bateram com "
            "o resultado do candle. Sinais em que a IA só foi 'sombra' (não "
            "decidiu a entrada real) são resolvidos por comparação virtual "
            "(paper-trade): preço de fechamento da vela vs. preço no "
            "instante do sinal.\n"
            "💡 A quebra por faixa de confiança mostra só entradas APROVADAS "
            "— use pra ver se confiança mais alta realmente virou mais acerto "
            "(ex.: '70-80%: 6W x 2L' vs '60-70%: 5W x 3L').")
        self._set_ai_stats_text("\n".join(linhas))

    def _on_ai_validation_toggle(self, *_):
        """Mostra/esconde o painel de configuração da Validação por IA externa."""
        try:
            if self.use_ai_validation.get():
                self.f_ai_body.pack(fill="x", pady=(4, 0))
            else:
                self.f_ai_body.pack_forget()
        except Exception:
            pass

    def _on_ico_ai_toggle(self, *_):
        """Mostra/esconde o painel de configuração do ICO IA 2.0."""
        try:
            if self.use_ico_ai.get():
                self.f_ico_ai_panel.pack(fill="x", pady=(4, 0))
            else:
                self.f_ico_ai_panel.pack_forget()
        except Exception:
            pass

    # =========================================================================
    # HYDRA V2 — helpers de leitura segura de campos da UI
    # =========================================================================

    def _hv2_get(self, attr, default):
        """Lê valor de Entry da UI, retornando default se vazio ou inexistente.
        FIX #1: substitui o padrão `getattr(...) and X.get() or default`, que
        descartava valor "0" (avaliado como falsy) e voltava ao default. Aqui
        só caímos no default se o widget não existe ou se está literalmente vazio."""
        widget = getattr(self, attr, None)
        if widget is None:
            return default
        try:
            val = widget.get()
            # Considera vazio (whitespace) como ausente — mas "0" é valor válido.
            if val is None or str(val).strip() == "":
                return default
            return val
        except Exception:
            return default

    def _hv2_bool(self, attr, default=False):
        """Lê BooleanVar da UI sem confundir False com ausência."""
        widget = getattr(self, attr, None)
        if widget is None:
            return bool(default)
        try:
            return bool(widget.get())
        except Exception:
            return bool(default)

    # =========================================================================
    # WHITELIST DE ATIVOS — operar apenas em uma lista específica
    # =========================================================================

    @staticmethod
    def _parse_asset_whitelist(raw):
        """Converte texto livre da whitelist em lista normalizada (upper, sem duplicatas).

        Aceita separação por vírgula, ponto-e-vírgula ou quebra de linha.
        Ignora itens vazios e espaços. Não força sufixo -OTC; o casamento contra
        o que está disponível é feito caso-insensível pelo engine."""
        if not raw:
            return []
        import re
        tokens = re.split(r"[,\n;]+", str(raw))
        seen = set()
        out = []
        for t in tokens:
            t = t.strip().upper()
            if not t or t in seen:
                continue
            seen.add(t)
            out.append(t)
        return out

    def _whitelist_get_text(self):
        """Lê o conteúdo atual do textarea da whitelist."""
        try:
            return self.txt_asset_whitelist.get("1.0", "end-1c")
        except Exception:
            return ""

    def _whitelist_set_text(self, text):
        try:
            self.txt_asset_whitelist.delete("1.0", "end")
            if text:
                self.txt_asset_whitelist.insert("1.0", text)
        except Exception:
            pass

    def _on_whitelist_toggle(self, *_):
        """Atualiza o status quando o checkbox é alternado."""
        self._whitelist_validate(silent=True)

    def _whitelist_clear(self):
        """Limpa o textarea da whitelist."""
        self._whitelist_set_text("")
        self._whitelist_validate(silent=True)

    def _whitelist_add_from_available(self):
        """Abre um diálogo com os ativos disponíveis hoje e permite marcar quais entram na whitelist."""
        c = self.colors
        available = list(getattr(self, "_available_assets_cache", []) or [])
        if not available:
            # Tenta puxar da lista do dashboard, se já tiver populado
            try:
                if hasattr(self, "combo_asset"):
                    available = list(self.combo_asset["values"])
            except Exception:
                available = []
        if not available:
            try:
                from tkinter import messagebox
                messagebox.showinfo(
                    "Whitelist de Ativos",
                    "Nenhum ativo disponível ainda. Conecte-se à corretora e aguarde "
                    "a atualização da lista de ativos antes de usar este botão.")
            except Exception:
                pass
            return

        # Pré-marca os que já estão na whitelist atual
        current = set(self._parse_asset_whitelist(self._whitelist_get_text()))

        win = tk.Toplevel(self.root)
        win.title("📥 Adicionar ativos à whitelist")
        win.geometry("360x460")
        win.configure(bg=c["bg_main"])
        try:
            win.transient(self.root)
            win.grab_set()
        except Exception:
            pass

        tk.Label(win, text="Selecione os ativos que devem entrar na whitelist:",
                 bg=c["bg_main"], fg=c["text_main"],
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=10, pady=(10, 4))

        # Frame com scroll
        _wf = tk.Frame(win, bg=c["bg_main"])
        _wf.pack(fill="both", expand=True, padx=10, pady=4)
        _cv = tk.Canvas(_wf, bg=c["bg_main"], highlightthickness=0)
        _sb = ttk.Scrollbar(_wf, orient="vertical", command=_cv.yview)
        _cv.configure(yscrollcommand=_sb.set)
        _sb.pack(side="right", fill="y")
        _cv.pack(side="left", fill="both", expand=True)
        _inner = tk.Frame(_cv, bg=c["bg_main"])
        _cv.create_window((0, 0), window=_inner, anchor="nw")
        _inner.bind("<Configure>", lambda e: _cv.configure(scrollregion=_cv.bbox("all")))

        vars_map = {}
        # Ordena: OTC primeiro, depois alfabético
        sorted_assets = sorted(available, key=lambda a: (0 if "OTC" in a.upper() else 1, a.upper()))
        for asset in sorted_assets:
            v = tk.BooleanVar(value=(asset.upper() in current))
            chk = ttk.Checkbutton(_inner, text=asset, variable=v)
            chk.pack(anchor="w", padx=4, pady=1)
            vars_map[asset] = v

        # Botões
        _bf = tk.Frame(win, bg=c["bg_main"])
        _bf.pack(fill="x", padx=10, pady=8)

        def _select_all_otc():
            for a, v in vars_map.items():
                if "OTC" in a.upper():
                    v.set(True)

        def _deselect_all():
            for v in vars_map.values():
                v.set(False)

        def _confirm():
            selected = [a for a, v in vars_map.items() if v.get()]
            # Mantém quem já estava na whitelist (mesmo que não esteja listado agora)
            existing = self._parse_asset_whitelist(self._whitelist_get_text())
            existing_set = {a.upper() for a in existing}
            final = list(existing)
            for a in selected:
                if a.upper() not in existing_set:
                    final.append(a.upper())
                    existing_set.add(a.upper())
            self._whitelist_set_text(", ".join(final))
            self._whitelist_validate(silent=True)
            win.destroy()

        ttk.Button(_bf, text="✅ Marcar OTCs", command=_select_all_otc).pack(side="left")
        ttk.Button(_bf, text="❌ Desmarcar todos", command=_deselect_all).pack(side="left", padx=6)
        ttk.Button(_bf, text="Confirmar", command=_confirm).pack(side="right")
        ttk.Button(_bf, text="Cancelar", command=win.destroy).pack(side="right", padx=6)

    def _whitelist_validate(self, silent=False):
        """Atualiza o label de status mostrando quantos ativos da whitelist
        casam com a lista atual de disponíveis. Útil para diagnosticar erros
        de digitação antes de iniciar o bot."""
        try:
            enabled = bool(self.var_asset_whitelist.get())
            tokens = self._parse_asset_whitelist(self._whitelist_get_text())
            if not enabled:
                self.lbl_asset_whitelist_status.config(
                    text="ℹ️ Whitelist desativada — operando todos disponíveis",
                    fg=self.colors["text_muted"])
                return
            if not tokens:
                self.lbl_asset_whitelist_status.config(
                    text="⚠️ Whitelist ATIVA mas vazia — nenhum ativo será operado!",
                    fg=self.colors["danger"])
                return
            available = list(getattr(self, "_available_assets_cache", []) or [])
            if not available:
                try:
                    if hasattr(self, "combo_asset"):
                        available = list(self.combo_asset["values"])
                except Exception:
                    available = []
            if not available:
                self.lbl_asset_whitelist_status.config(
                    text=f"✅ Whitelist com {len(tokens)} ativo(s) — "
                         f"validação de correspondência só após conectar",
                    fg=self.colors["secondary"])
                return
            avail_upper = {a.upper() for a in available}
            matched = [t for t in tokens if t in avail_upper]
            unmatched = [t for t in tokens if t not in avail_upper]
            if unmatched:
                self.lbl_asset_whitelist_status.config(
                    text=f"⚠️ {len(matched)}/{len(tokens)} ativo(s) casaram. "
                         f"Não encontrados: {', '.join(unmatched[:5])}"
                         f"{'…' if len(unmatched) > 5 else ''}",
                    fg=self.colors.get("warning", "#f0a500"))
            else:
                self.lbl_asset_whitelist_status.config(
                    text=f"✅ {len(matched)}/{len(tokens)} ativo(s) válidos — pronto para operar só nesses",
                    fg=self.colors["success"])
        except Exception:
            pass

    # =========================================================================
    # BLACKLIST DE ATIVOS — nunca operar em uma lista específica
    # =========================================================================

    def _blacklist_get_text(self):
        """Lê o conteúdo atual do textarea da blacklist."""
        try:
            return self.txt_asset_blacklist.get("1.0", "end-1c")
        except Exception:
            return ""

    def _blacklist_set_text(self, text):
        try:
            self.txt_asset_blacklist.delete("1.0", "end")
            if text:
                self.txt_asset_blacklist.insert("1.0", text)
        except Exception:
            pass

    def _on_blacklist_toggle(self, *_):
        """Atualiza o status quando o checkbox da blacklist é alternado."""
        self._blacklist_validate(silent=True)

    def _blacklist_clear(self):
        """Limpa o textarea da blacklist."""
        self._blacklist_set_text("")
        self._blacklist_validate(silent=True)

    def _blacklist_add_from_available(self):
        """Abre um diálogo com os ativos disponíveis hoje e permite marcar quais entram na blacklist."""
        c = self.colors
        available = list(getattr(self, "_available_assets_cache", []) or [])
        if not available:
            try:
                if hasattr(self, "combo_asset"):
                    available = list(self.combo_asset["values"])
            except Exception:
                available = []
        if not available:
            try:
                from tkinter import messagebox
                messagebox.showinfo(
                    "Blacklist de Ativos",
                    "Nenhum ativo disponível ainda. Conecte-se à corretora e aguarde "
                    "a atualização da lista de ativos antes de usar este botão.")
            except Exception:
                pass
            return

        # Pré-marca os que já estão na blacklist atual (reaproveita o mesmo
        # parser de texto livre usado na whitelist — a tokenização é idêntica)
        current = set(self._parse_asset_whitelist(self._blacklist_get_text()))

        win = tk.Toplevel(self.root)
        win.title("📥 Adicionar ativos à blacklist")
        win.geometry("360x460")
        win.configure(bg=c["bg_main"])
        try:
            win.transient(self.root)
            win.grab_set()
        except Exception:
            pass

        tk.Label(win, text="Selecione os ativos que NUNCA devem ser operados:",
                 bg=c["bg_main"], fg=c["text_main"],
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=10, pady=(10, 4))

        _wf = tk.Frame(win, bg=c["bg_main"])
        _wf.pack(fill="both", expand=True, padx=10, pady=4)
        _cv = tk.Canvas(_wf, bg=c["bg_main"], highlightthickness=0)
        _sb = ttk.Scrollbar(_wf, orient="vertical", command=_cv.yview)
        _cv.configure(yscrollcommand=_sb.set)
        _sb.pack(side="right", fill="y")
        _cv.pack(side="left", fill="both", expand=True)
        _inner = tk.Frame(_cv, bg=c["bg_main"])
        _cv.create_window((0, 0), window=_inner, anchor="nw")
        _inner.bind("<Configure>", lambda e: _cv.configure(scrollregion=_cv.bbox("all")))

        vars_map = {}
        sorted_assets = sorted(available, key=lambda a: (0 if "OTC" in a.upper() else 1, a.upper()))
        for asset in sorted_assets:
            v = tk.BooleanVar(value=(asset.upper() in current))
            chk = ttk.Checkbutton(_inner, text=asset, variable=v)
            chk.pack(anchor="w", padx=4, pady=1)
            vars_map[asset] = v

        _bf = tk.Frame(win, bg=c["bg_main"])
        _bf.pack(fill="x", padx=10, pady=8)

        def _select_all_otc():
            for a, v in vars_map.items():
                if "OTC" in a.upper():
                    v.set(True)

        def _deselect_all():
            for v in vars_map.values():
                v.set(False)

        def _confirm():
            selected = [a for a, v in vars_map.items() if v.get()]
            existing = self._parse_asset_whitelist(self._blacklist_get_text())
            existing_set = {a.upper() for a in existing}
            final = list(existing)
            for a in selected:
                if a.upper() not in existing_set:
                    final.append(a.upper())
                    existing_set.add(a.upper())
            self._blacklist_set_text(", ".join(final))
            self._blacklist_validate(silent=True)
            win.destroy()

        ttk.Button(_bf, text="✅ Marcar OTCs", command=_select_all_otc).pack(side="left")
        ttk.Button(_bf, text="❌ Desmarcar todos", command=_deselect_all).pack(side="left", padx=6)
        ttk.Button(_bf, text="Confirmar", command=_confirm).pack(side="right")
        ttk.Button(_bf, text="Cancelar", command=win.destroy).pack(side="right", padx=6)

    def _blacklist_validate(self, silent=False):
        """Atualiza o label de status mostrando quantos ativos da blacklist
        casam com a lista atual de disponíveis (mesma lógica da whitelist)."""
        try:
            enabled = bool(self.var_asset_blacklist.get())
            tokens = self._parse_asset_whitelist(self._blacklist_get_text())
            if not enabled:
                self.lbl_asset_blacklist_status.config(
                    text="ℹ️ Blacklist desativada — nenhum ativo bloqueado",
                    fg=self.colors["text_muted"])
                return
            if not tokens:
                self.lbl_asset_blacklist_status.config(
                    text="⚠️ Blacklist ATIVA mas vazia — nenhum efeito",
                    fg=self.colors.get("warning", "#f0a500"))
                return
            available = list(getattr(self, "_available_assets_cache", []) or [])
            if not available:
                try:
                    if hasattr(self, "combo_asset"):
                        available = list(self.combo_asset["values"])
                except Exception:
                    available = []
            if not available:
                self.lbl_asset_blacklist_status.config(
                    text=f"🚫 Blacklist com {len(tokens)} ativo(s) — "
                         f"validação de correspondência só após conectar",
                    fg=self.colors["secondary"])
                return
            avail_upper = {a.upper() for a in available}
            matched = [t for t in tokens if t in avail_upper]
            unmatched = [t for t in tokens if t not in avail_upper]
            msg = f"🚫 {len(matched)}/{len(tokens)} ativo(s) bloqueado(s) e disponível(is) agora"
            if unmatched:
                msg += (f" | Sem correspondência: {', '.join(unmatched[:5])}"
                        f"{'…' if len(unmatched) > 5 else ''}")
            self.lbl_asset_blacklist_status.config(text=msg, fg=self.colors["success"])
        except Exception:
            pass

    def _on_strategy_change(self, event=None):
        """Chamado ao selecionar estratégia: mostra painel FIT/SEAL se aplicável + popup de dicas."""
        strat = self.combo_strategy.get()
        # Leque de Médias foi desenhada e testada em M15 — auto-seleciona
        # o timeframe pra evitar que fique rodando com o padrão (M1), onde
        # as EMAs curtas (3/5) geram ruído/falsos cruzamentos em excesso.
        try:
            if strat == "Leque de Médias (Rei das Binárias)":
                self.combo_timeframe.set("15 min (900s)")
        except Exception:
            pass
        # Mostra/esconde painel de parâmetros FIT
        try:
            if strat == "FIT (@fitrader)":
                self.f_fit_frame.grid(row=13, column=0, columnspan=3,
                                      sticky="ew", padx=8, pady=(2, 4))
            else:
                self.f_fit_frame.grid_remove()
        except Exception:
            pass
        # Mostra/esconde painel de parâmetros FIT V2
        try:
            if strat == "FIT V2 (@fitrader)":
                self.f_fit2_frame.grid(row=13, column=0, columnspan=3,
                                       sticky="ew", padx=8, pady=(2, 4))
            else:
                self.f_fit2_frame.grid_remove()
        except Exception:
            pass
        # Mostra/esconde painel de parâmetros SEAL
        try:
            if strat == "SEAL":
                self.f_seal_frame.grid(row=14, column=0, columnspan=3,
                                       sticky="ew", padx=8, pady=(2, 4))
            else:
                self.f_seal_frame.grid_remove()
        except Exception:
            pass
        # Mostra/esconde painel de parâmetros HYDRA OTC V2
        try:
            if strat == "HYDRA OTC V2 (Anti-Manipulação)":
                self.f_hydra_v2_frame.grid(row=15, column=0, columnspan=3,
                                            sticky="ew", padx=8, pady=(2, 4))
            else:
                self.f_hydra_v2_frame.grid_remove()
        except Exception:
            pass
        # Mostra/esconde painel de parâmetros HYDRA OTC V3
        try:
            if strat == "HYDRA OTC V3 (IA Anti-Algoritmo)":
                self.f_hydra_v3_frame.grid(row=16, column=0, columnspan=3,
                                            sticky="ew", padx=8, pady=(2, 4))
            else:
                self.f_hydra_v3_frame.grid_remove()
        except Exception:
            pass
        # Popup de dicas (assíncrono para não travar o evento)
        if event is not None:
            self.root.after(100, self._show_strategy_tips)

    def _show_strategy_tips(self, event=None):
        """Popup com descrição, confluências recomendadas, filtros e avisos da estratégia selecionada."""
        strat = self.combo_strategy.get()
        tips  = self._STRATEGY_TIPS.get(strat)
        if not tips:
            return  # estratégia não mapeada — sem popup

        c   = self.colors
        bg  = c["bg_main"]
        bg_a = c["bg_card"]
        pri  = c["primary"]
        txt  = c["text_main"]
        mut  = c["text_muted"]
        ok   = c["success"]
        warn = c["warning"]
        err  = c["danger"]

        win = tk.Toplevel(self.root)
        win.title(f"📊 {strat}")
        win.geometry("520x480")
        win.configure(bg=bg)
        win.resizable(False, False)
        win.grab_set()

        # ── Header ──
        hdr = tk.Frame(win, bg=pri, pady=10)
        hdr.pack(fill="x")
        tk.Label(hdr, text=f"📊  {strat}", font=("Segoe UI", 13, "bold"),
                 bg=pri, fg="white").pack(padx=14, anchor="w")

        # ── Corpo scrollável ──
        canvas   = tk.Canvas(win, bg=bg, highlightthickness=0)
        scrollbar = ttk.Scrollbar(win, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        body = tk.Frame(canvas, bg=bg, padx=14, pady=10)
        _wid = canvas.create_window((0, 0), window=body, anchor="nw")

        def _on_resize(e):
            canvas.itemconfig(_wid, width=e.width)
        canvas.bind("<Configure>", _on_resize)
        body.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))

        def _section(title, color, items_or_text, is_list=True):
            sec = tk.Frame(body, bg=bg_a, padx=10, pady=8)
            sec.pack(fill="x", pady=5)
            tk.Label(sec, text=title, font=("Segoe UI", 10, "bold"),
                     bg=bg_a, fg=color).pack(anchor="w", pady=(0, 4))
            if is_list:
                for item in items_or_text:
                    row = tk.Frame(sec, bg=bg_a)
                    row.pack(fill="x", pady=1)
                    tk.Label(row, text="•", bg=bg_a, fg=color,
                             font=("Segoe UI", 10)).pack(side="left", padx=(0, 6))
                    tk.Label(row, text=item, bg=bg_a, fg=txt,
                             font=("Segoe UI", 9), wraplength=440, anchor="w",
                             justify="left").pack(side="left", fill="x", expand=True)
            else:
                tk.Label(sec, text=items_or_text, bg=bg_a, fg=txt,
                         font=("Segoe UI", 9), wraplength=460, anchor="w",
                         justify="left").pack(anchor="w")

        # ── Seção 1: Descrição ──
        _section("📖  Descrição", pri, tips["desc"], is_list=False)

        # ── Seção 2: Confluências ──
        _section("✅  Confluências Recomendadas", ok, tips["confluences"])

        # ── Seção 3: Filtros ──
        _section("🔧  Filtros Recomendados", warn, tips["filters"])

        # ── Seção 4: Atenção ──
        _section("⚠️  Atenção / Evitar", err, tips["avoid"], is_list=False)

        # ── Botão fechar ──
        tk.Button(win, text="✕  Fechar", command=win.destroy,
                  bg=bg, fg=mut, relief="flat", cursor="hand2",
                  font=("Segoe UI", 9), padx=12, pady=6).pack(pady=(6, 10))

    # =========================================================================
    # MUDANÇA DE GERENCIAMENTO — mostra/esconde UI Masaniello + aviso banca mínima
    # =========================================================================

    # =========================================================================
    # FENIX - CALCULO AUTOMATICO DA SEQUENCIA DE CINZAS
    # =========================================================================
    @staticmethod
    def _fenix_calc_seq(attack, payout):
        """Calcula a sequência de 6 recuperações Fênix baseada no ataque e payout.

        A falha de uma recuperação completa tem prejuízo líquido igual à Mão 1:
        - se a Mão 1 perde, perde a stake da Mão 1;
        - se a Mão 1 ganha e o Soros perde, o lucro da Mão 1 abate a stake Soros.
        Por isso o próximo nível soma apenas a Mão 1 à dívida, espelhando a engine.
        """
        import math

        p = max(0.01, payout)
        seq  = []
        debt = attack
        for _ in range(6):
            # Lucro completo = lucro Mao1 + lucro Soros:
            # stake*p + (stake + stake*p)*p = stake*p*(2+p)
            stake = debt / (p * (2.0 + p))
            stake = max(0.01, math.ceil(stake * 100.0) / 100.0)
            seq.append(stake)
            debt = round(debt + stake, 2)
        return seq

    def _fenix_recalc_all(self, *_):
        if not hasattr(self, 'lbl_fenix_seq'):
            return
        try:
            attack = float(self.entry_fenix_attack.get())
            payout = float(self.entry_payout.get()) / 100.0 if hasattr(self, 'entry_payout') else 0.85
        except (ValueError, AttributeError):
            return
        seq     = self._fenix_calc_seq(attack, payout)
        seq_str = ','.join(f'{v:.2f}' for v in seq)
        worst   = round(attack + sum(seq), 2)
        self.lbl_fenix_seq.config(text=f'{seq_str}  (pior: R${worst:.2f})')

    def _on_mart_recovery_toggle(self, *_):
        """Mostra/esconde sub-painel de configuração do Martingale Recuperação."""
        try:
            enabled = self.use_mart_recovery.get()
            if hasattr(self, "f_mart_rec_sub"):
                if enabled:
                    self.f_mart_rec_sub.grid()
                else:
                    self.f_mart_rec_sub.grid_remove()
        except Exception:
            pass

    def _on_mgmt_change(self, event=None):
        """Mostra/esconde os painéis de parâmetros conforme o gerenciamento selecionado."""
        try:
            _raw_mgmt = self.combo_management.get()
            mgmt = _sanitize_management_name(_raw_mgmt)
            if mgmt != _raw_mgmt:
                self.combo_management.set(mgmt)
            # Mapeamento: management → quais frames mostrar
            show_mart     = mgmt in ("Martingale", "Martingale Próximo Sinal")
            show_soros    = mgmt == "Soros"
            show_4x2      = mgmt == "4x2"
            show_masa     = mgmt in ("Masaniello", "Masaniello 2.0")
            show_hydra    = mgmt == "HYDRA"
            show_hp       = False
            show_fenix    = False
            show_regenesis= mgmt == "REGENESIS TOP"
            show_orion    = mgmt in ("ORION VAULT TURBO", "ORION HYBRID MATRIX")
            show_busters  = mgmt == "BUSTERS"
            show_titan    = mgmt == "TITAN"
            show_os       = mgmt == "OVERDRIVE SHADOW"
            show_neural   = mgmt == "Protocolo Neural"
            show_gaf      = mgmt == "G.A.F."
            show_salvation = mgmt == "SALVATION"
            show_hybrid_ai = mgmt == "Híbrido IA"

            def _show(frame, condition):
                if condition:
                    frame.pack(fill="x", pady=4)
                else:
                    frame.pack_forget()

            show_mf = mgmt == "Mão Fixa"
            _show(self.f_mf_frame,         show_mf)
            _show(self.f_mart_frame,       show_mart)
            _show(self.f_soros_frame,      show_soros)
            if hasattr(self, "f_4x2_frame"):
                _show(self.f_4x2_frame,    show_4x2)
            _show(self.f_masaniello_frame, show_masa)
            if hasattr(self, "f_hydra_frame"):
                _show(self.f_hydra_frame, show_hydra)
            if hasattr(self, "f_hp_frame"):
                _show(self.f_hp_frame, show_hp)
            if hasattr(self, "f_fenix_frame"):
                _show(self.f_fenix_frame, show_fenix)
            if show_fenix:
                self._fenix_recalc_all()
            if hasattr(self, "f_regenesis_frame"):
                _show(self.f_regenesis_frame, show_regenesis)
            if hasattr(self, "f_orion_frame"):
                _show(self.f_orion_frame, show_orion)
            if hasattr(self, "f_busters_frame"):
                _show(self.f_busters_frame, show_busters)
            if hasattr(self, "f_busters20_frame"):
                _show(self.f_busters20_frame, False)
            if hasattr(self, "f_titan_frame"):
                _show(self.f_titan_frame, show_titan)
            if hasattr(self, "f_gaf_frame"):
                _show(self.f_gaf_frame, show_gaf)
            if hasattr(self, "f_salvation_frame"):
                _show(self.f_salvation_frame, show_salvation)
            if hasattr(self, "f_os_frame"):
                _show(self.f_os_frame, show_os)
            if hasattr(self, "f_neural_frame"):
                _show(self.f_neural_frame, show_neural)
            if hasattr(self, "f_hybrid_ai_frame"):
                _show(self.f_hybrid_ai_frame, show_hybrid_ai)

            # ── Atualiza preview da sequência HYDRA com valores reais ─────────
            if show_hydra and hasattr(self, "lbl_hydra_seq_preview"):
                try:
                    base_str = self.entry_amount.get().strip()
                    base_v   = float(base_str) if base_str else 2.0
                    _HYDRA_RATIOS = [1.0, 1.0, 1.0, 1.5, 2.0, 2.5, 3.5, 5.0, 7.0, 10.0, 13.5, 17.0]
                    seq_str = "  →  ".join(f"R${round(r * base_v, 2):.2f}" for r in _HYDRA_RATIOS)
                    stop_total = sum(round(r * base_v, 2) for r in _HYDRA_RATIOS)
                    self.lbl_hydra_seq_preview.config(
                        text=f"Sequência: {seq_str}\nStop Loss total: R${stop_total:.2f}")
                except Exception:
                    pass


            # Oculta frames de gerenciamentos removidos (se ainda existirem na UI carregada)
            if hasattr(self, "f_caa_frame"):  self.f_caa_frame.pack_forget()
            if hasattr(self, "f_safs_frame"): self.f_safs_frame.pack_forget()

            # ── Atualiza label do card "Max Gale" no dashboard conforme gestão ──
            if hasattr(self, "lbl_max_gale_title") and self.lbl_max_gale_title:
                _label, _emoji = _MAX_CARD_LABELS.get(mgmt, ("Max Gale", "⚡"))
                try:
                    self.lbl_max_gale_title.config(text=f"{_emoji} {_label}")
                except Exception:
                    pass
        except Exception:
            pass

        # Aviso de banca mínima necessária (apenas ao mudar, não na inicialização)
        if event is not None:
            self.root.after(200, self._show_min_bank_warning)

    def _show_min_bank_warning(self):
        """Calcula e exibe banca mínima necessária para a gestão atual."""
        try:
            mgmt       = _sanitize_management_name(self.combo_management.get())
            base_str   = self.entry_amount.get().strip()
            stop_str   = self.entry_stop_loss.get().strip()
            factor_str = self.entry_martingale_factor.get().strip()
            levels_str = self.entry_martingale_levels.get().strip()
            soros_str  = self.entry_soros_levels.get().strip()

            base   = float(base_str)   if base_str   else 2.0
            stop   = float(stop_str)   if stop_str   else 50.0
            factor = float(factor_str) if factor_str else 2.0
            levels = int(levels_str)   if levels_str and levels_str.isdigit() else 2
            soros  = int(soros_str)    if soros_str  and soros_str.isdigit()  else 3

            min_bank = 0.0
            details  = ""

            if mgmt in ("Martingale", "Martingale Próximo Sinal"):
                # Soma de todos os gales: base * (1 + f + f² + ... + f^N)
                total_loss = sum(base * (factor ** i) for i in range(levels + 1))
                min_bank   = total_loss + stop
                mgmt_label = "Martingale PS" if mgmt == "Martingale Próximo Sinal" else "Martingale"
                details    = (f"Base ${base:.2f}  ×  {levels} gales  (fator {factor})\n"
                              f"Pior ciclo total: ${total_loss:.2f}\n"
                              f"({mgmt_label}: gale entra no próximo sinal)\n"
                              f"+ Stop Loss buffer: ${stop:.2f}")

            elif mgmt == "Soros":
                # Pior caso: win → win → ... → loss em cada nível
                # Cada entrada nova = base + lucro_acumulado
                # Pior caso é perder tudo no último nível Soros
                # Estimativa: perde o valor do nível mais alto (base * 2^soros aprox)
                max_stake  = base + base * soros  # simplificado (base + win_acumulado)
                min_bank   = max_stake + stop
                details    = (f"Base ${base:.2f}  →  {soros} níveis Soros\n"
                              f"Maior stake estimada: ${max_stake:.2f}\n"
                              f"+ Stop Loss buffer: ${stop:.2f}")


            elif mgmt in ("Masaniello", "Masaniello 2.0"):
                try:
                    capital = float(self.entry_masa_capital.get())
                    total_t = int(self.entry_masa_total.get())
                    if mgmt == "Masaniello 2.0":
                        min_bank = capital * 4 + stop
                        details  = (f"Masaniello 2.0 Ciclo Vivo\n"
                                    f"Base: ${capital:.2f} | ciclo: {total_t} trades\n"
                                    f"Teto adaptativo: sinal + divida + Stop Loss\n"
                                    f"+ Stop Loss buffer: ${stop:.2f}")
                    else:
                        min_bank = capital + stop
                        details  = (f"Capital Masaniello: ${capital:.2f}\n"
                                    f"Ciclo: {total_t} trades\n"
                                    f"+ Stop Loss buffer: ${stop:.2f}")
                except Exception:
                    min_bank = base * 20 + stop
                    details  = "Configure Capital/Total antes de verificar."

            elif mgmt == "Mão Fixa":
                trades_possible = int(stop / base) if base > 0 else 0
                min_bank = stop + base * 3
                details  = (f"Base fixa ${base:.2f}\n"
                            f"Stop Loss: ${stop:.2f}  ({trades_possible} losses possíveis)\n"
                            f"+ Margem de segurança: ${base * 3:.2f}")



            elif mgmt == "HYDRA":
                _HYDRA_RATIOS = [1.0, 1.0, 1.0, 1.5, 2.0, 2.5, 3.5, 5.0, 7.0, 10.0, 13.5, 17.0]
                hydra_seq  = [round(r * base, 2) for r in _HYDRA_RATIOS]
                stop_total = sum(hydra_seq)
                seq_str    = "  ".join(f"R${v:.2f}" for v in hydra_seq)
                min_bank   = stop_total + stop
                details    = (
                    f"Base R${base:.2f}  →  12 degraus fixos\n"
                    f"Sequência: {seq_str}\n"
                    f"Stop Loss (12 losses seguidos): R${stop_total:.2f}\n"
                    f"+ Stop Loss buffer: R${stop:.2f}\n"
                    f"Você precisa de 12 erros consecutivos para quebrar."
                )

            elif mgmt == "HYDRA Predador":
                try:
                    hp_bat  = float(getattr(self, "entry_hp_batedor",  None) and self.entry_hp_batedor.get()  or base)
                    hp_pred = float(getattr(self, "entry_hp_predador", None) and self.entry_hp_predador.get() or base * 5)
                except Exception:
                    hp_bat  = base
                    hp_pred = base * 5
                # Pior caso consecutivo: 15 Predadores perdidos (banca R$150 com pred=R$10)
                losses_possible_bat  = int(stop / hp_bat)  if hp_bat  > 0 else 0
                losses_possible_pred = int(stop / hp_pred) if hp_pred > 0 else 0
                min_bank = stop + hp_pred * 3  # margem de segurança
                details  = (
                    f"🐍 Batedor: R${hp_bat:.2f}  (até {losses_possible_bat} erros antes do stop)\n"
                    f"🦖 Predador: R${hp_pred:.2f}  (até {losses_possible_pred} erros antes do stop)\n"
                    f"SEM escalada no loss — mesma entrada após cada erro\n"
                    f"Stop Loss buffer: R${stop:.2f}\n"
                    f"Margem de segurança sugerida: R${min_bank:.2f}"
                )

            elif mgmt == "Fênix":
                try:
                    fnx_attack = float(getattr(self, "entry_fenix_attack", None) and self.entry_fenix_attack.get() or "15.00")
                    payout_ref = float(self.entry_payout.get()) / 100.0 if hasattr(self, "entry_payout") else 0.85
                    rec_seq    = self._fenix_calc_seq(fnx_attack, payout_ref)
                except Exception:
                    fnx_attack = 15.0
                    rec_seq    = self._fenix_calc_seq(fnx_attack, 0.85)
                worst_loss = fnx_attack + sum(rec_seq)  # ataque + todas as Cinzas perdendo Mao1
                min_bank   = worst_loss + stop
                rec_str    = " → ".join(f"R${v:.2f}" for v in rec_seq)
                details    = (
                    f"⚡ Ataque: R${fnx_attack:.2f} (WIN mantém Ataque)\n"
                    f"🔥 Cinzas: {rec_str}\n"
                    f"Risco líquido (7 falhas): R${worst_loss:.2f}\n"
                    f"+ Stop Loss buffer: R${stop:.2f}\n"
                    f"7 vidas = 1 ataque + 6 recuperações com Soros"
                )

            elif mgmt == "REGENESIS TOP":
                try:
                    rt_pct = float(getattr(self, "entry_regenesis_recovery_pct", None)
                                   and self.entry_regenesis_recovery_pct.get() or "100")
                    rt_test = float(getattr(self, "entry_regenesis_test_stake", None)
                                    and self.entry_regenesis_test_stake.get() or "2.00")
                    rt_start = int(float(getattr(self, "entry_regenesis_start_losses", None)
                                         and self.entry_regenesis_start_losses.get() or "3"))
                    rt_wr = float(getattr(self, "entry_regenesis_min_wr", None)
                                  and self.entry_regenesis_min_wr.get() or "55")
                    rt_ops = int(float(getattr(self, "entry_regenesis_min_ops", None)
                                       and self.entry_regenesis_min_ops.get() or "2"))
                    rt_top = int(float(getattr(self, "entry_regenesis_top_n", None)
                                       and self.entry_regenesis_top_n.get() or "4"))
                    rt_cap = float(getattr(self, "entry_regenesis_max_mult", None)
                                   and self.entry_regenesis_max_mult.get() or "5")
                except Exception:
                    rt_pct, rt_test, rt_start, rt_wr, rt_ops, rt_top, rt_cap = 100.0, 2.0, 3, 55.0, 2, 4, 5.0
                min_bank = stop + (base * max(1.0, rt_cap))
                details = (
                    f"♻ Recupera {rt_pct:g}% da dívida por tentativa\n"
                    f"🧪 Stake teste: R${rt_test:.2f} até formar Top {rt_top}\n"
                    f"🚦 Libera recuperação após {rt_start} loss(es) seguidos\n"
                    f"🏆 Recuperação só no Top {rt_top} da sessão | WR mín. {rt_wr:g}% | mín. {rt_ops} ops\n"
                    f"🛡️ Sem Top pronto: continua testando com stake teste\n"
                    f"🚧 Teto recuperação: {rt_cap:g}x entrada base"
                )
                try:
                    rt_test_ops = int(float(getattr(self, "entry_regenesis_test_ops", None)
                                            and self.entry_regenesis_test_ops.get() or "10"))
                    rt_caution_pct = float(getattr(self, "entry_regenesis_caution_pct", None)
                                           and self.entry_regenesis_caution_pct.get() or "50")
                    rt_caution_ops = int(float(getattr(self, "entry_regenesis_caution_ops", None)
                                               and self.entry_regenesis_caution_ops.get() or "10"))
                    details = (
                        f"F1: {rt_test_ops} operacoes teste com stake R${rt_test:.2f}\n"
                        f"Recuperacao direta F2: {rt_pct:g}% da divida\n"
                        f"Recuperacao/Soros opera no Top {rt_top} por WR da sessao\n"
                        f"F3: 2 tentativas Soros 2W + 1 tentativa Soros 3W\n"
                        f"F4/F5: {rt_caution_ops} ops teste e alvo parcial {rt_caution_pct:g}%\n"
                        f"Teto de stake recuperadora: {rt_cap:g}x entrada base"
                    )
                except Exception:
                    pass

            elif mgmt in ("ORION VAULT TURBO", "ORION HYBRID MATRIX"):
                try:
                    o_probe = float(getattr(self, "entry_orion_probe_stake", None)
                                    and self.entry_orion_probe_stake.get() or "2.00")
                    o_probe_ops = int(float(getattr(self, "entry_orion_probe_ops", None)
                                            and self.entry_orion_probe_ops.get() or "12"))
                    o_top = int(float(getattr(self, "entry_orion_top_n", None)
                                      and self.entry_orion_top_n.get() or "3"))
                    o_wr = float(getattr(self, "entry_orion_min_asset_wr", None)
                                 and self.entry_orion_min_asset_wr.get() or "65")
                    o_ops = int(float(getattr(self, "entry_orion_min_asset_ops", None)
                                      and self.entry_orion_min_asset_ops.get() or "3"))
                    o_rec = float(getattr(self, "entry_orion_recovery_pct", None)
                                  and self.entry_orion_recovery_pct.get() or "30")
                    o_turbo = float(getattr(self, "entry_orion_turbo_recovery_pct", None)
                                    and self.entry_orion_turbo_recovery_pct.get() or "60")
                    o_crit = float(getattr(self, "entry_orion_critical_debt_pct", None)
                                   and self.entry_orion_critical_debt_pct.get() or "45")
                    o_cap = float(getattr(self, "entry_orion_max_mult", None)
                                  and self.entry_orion_max_mult.get() or "6")
                    o_burst = int(float(getattr(self, "entry_orion_max_burst", None)
                                        and self.entry_orion_max_burst.get() or "2"))
                    o_freeze = int(float(getattr(self, "entry_orion_freeze_ops", None)
                                         and self.entry_orion_freeze_ops.get() or "2"))
                    o_probe_debt = int(float(getattr(self, "entry_orion_debt_probe_max", None)
                                             and self.entry_orion_debt_probe_max.get() or "3"))
                    o_flex_wr = float(getattr(self, "entry_orion_fallback_wr", None)
                                      and self.entry_orion_fallback_wr.get() or "50")
                except Exception:
                    o_probe, o_probe_ops, o_top, o_wr, o_ops = 2.0, 12, 3, 65.0, 3
                    o_rec, o_turbo, o_crit, o_cap, o_burst, o_freeze = 30.0, 60.0, 45.0, 6.0, 2, 2
                    o_probe_debt, o_flex_wr = 3, 50.0
                min_bank = stop + (base * max(1.0, o_cap))
                if mgmt == "ORION HYBRID MATRIX":
                    try:
                        h_total = int(float(getattr(self, "entry_orion_hybrid_cycle_trades", None)
                                            and self.entry_orion_hybrid_cycle_trades.get() or "6"))
                        h_wins = int(float(getattr(self, "entry_orion_hybrid_target_wins", None)
                                           and self.entry_orion_hybrid_target_wins.get() or "4"))
                        h_rec = float(getattr(self, "entry_orion_hybrid_recovery_pct", None)
                                      and self.entry_orion_hybrid_recovery_pct.get() or "30")
                        h_turbo = float(getattr(self, "entry_orion_hybrid_turbo_pct", None)
                                        and self.entry_orion_hybrid_turbo_pct.get() or "50")
                        h_soros = int(float(getattr(self, "entry_orion_hybrid_soros_steps", None)
                                            and self.entry_orion_hybrid_soros_steps.get() or "2"))
                        h_gales = int(float(getattr(self, "entry_orion_hybrid_micro_gales", None)
                                            and self.entry_orion_hybrid_micro_gales.get() or "1"))
                    except Exception:
                        h_total, h_wins, h_rec, h_turbo, h_soros, h_gales = 6, 4, 30.0, 50.0, 2, 1
                    details = (
                        f"Sonda: {o_probe_ops} ops com stake R${o_probe:.2f}\n"
                        f"Recovery nos Top {o_top} | WR mín. {o_wr:g}% | mín. {o_ops} ops\n"
                        f"Ciclo Masaniello: {h_wins}W/{h_total} ops | alvo {h_rec:g}% normal / {h_turbo:g}% turbo\n"
                        f"Soros curto: {h_soros} passo(s) | micro-gale: {h_gales}\n"
                        f"Flex após {o_probe_debt} sondas com dívida, aceita WR ≥ {o_flex_wr:g}%\n"
                        f"Teto de stake: {o_cap:g}x entrada base + buffer pré-Stop"
                    )
                else:
                    details = (
                        f"Sonda: {o_probe_ops} ops com stake R${o_probe:.2f}\n"
                        f"Recovery nos Top {o_top} da sessão | WR mín. {o_wr:g}% | mín. {o_ops} ops\n"
                        f"Normal recupera {o_rec:g}% da dívida por entrada\n"
                        f"Turbo recupera {o_turbo:g}% quando dívida ≥ {o_crit:g}% do Stop Loss\n"
                        f"Rajada máx: {o_burst} win(s) | gelo após falha: {o_freeze} op(s)\n"
                        f"Flex: após {o_probe_debt} sondas com dívida, aceita WR ≥ {o_flex_wr:g}%\n"
                        f"Teto de stake recuperadora: {o_cap:g}x entrada base"
                    )

            elif mgmt == "BUSTERS":
                try:
                    f1_lim = float(getattr(self, "entry_busters_f1_limit", None)
                                   and self.entry_busters_f1_limit.get() or "17.00")
                    f3_pct = float(getattr(self, "entry_busters_f3_recovery_pct", None)
                                   and self.entry_busters_f3_recovery_pct.get() or "50")
                    f3_pct = max(1.0, min(100.0, f3_pct))
                    prog_on = bool(getattr(self, "var_busters_progressive", None)
                                   and self.var_busters_progressive.get())
                    prog_mult = float(getattr(self, "entry_busters_progressive_mult", None)
                                      and self.entry_busters_progressive_mult.get() or "2.0")
                    prog_max = int(float(getattr(self, "entry_busters_progressive_max", None)
                                         and self.entry_busters_progressive_max.get() or "4"))
                    payout = float(self.entry_masa_payout.get()) / 100.0 if hasattr(self, "entry_masa_payout") else 0.85
                    _f2_lim  = round((stop - f1_lim) * 0.5, 2) if stop > f1_lim else 0
                    # F3 worst case: f1_lim + f2_lim + overhead losses in soros L2
                    _total_worst = round(f1_lim + _f2_lim, 2)
                    min_bank = _total_worst + stop
                    details  = (
                        f"🟢 F1 Teto: R${f1_lim:.2f}  (recovery 50% a cada loss)\n"
                        f"🟡 F2 Limite: R${_f2_lim:.2f}  (50% do stop restante)\n"
                        f"🔴 F3 Soros 2 entradas recupera {f3_pct:g}% da dívida → F2 Soros no residual\n"
                        f"Progressivo F1: {'ON x' + f'{prog_mult:g}' + f' max {prog_max}' if prog_on else 'OFF'}\n"
                        f"Dívida máx: R${_total_worst:.2f} | Payout: {payout*100:.0f}%\n"
                        f"+ Stop Loss buffer: R${stop:.2f}"
                    )
                except Exception:
                    min_bank = base * 30 + stop
                    details  = "Configure os campos antes de verificar."

            elif mgmt == "G.A.F.":
                try:
                    g_mao0 = float(getattr(self, "entry_gaf_mao0", None)
                                   and self.entry_gaf_mao0.get() or "4.00")
                    g_mao1 = float(getattr(self, "entry_gaf_mao1", None)
                                   and self.entry_gaf_mao1.get() or "5.72")
                    g_mao2 = float(getattr(self, "entry_gaf_mao2", None)
                                   and self.entry_gaf_mao2.get() or "6.32")
                    g_mao3 = float(getattr(self, "entry_gaf_mao3", None)
                                   and self.entry_gaf_mao3.get() or "10.63")
                    g_stop = float(getattr(self, "entry_gaf_stop_loss", None)
                                   and self.entry_gaf_stop_loss.get() or "100.00")
                except Exception:
                    g_mao0, g_mao1, g_mao2, g_mao3, g_stop = 4.00, 5.72, 6.32, 10.63, 100.00
                # Pior ciclo "curto" que se repete indefinidamente: MÃO 0 LOSS
                # (-g_mao0) seguida de MÃO 2 LOSS (-g_mao2) — a MÃO 3 (Resgate)
                # só é alcançada depois de um WIN, nunca em sequência de losses
                # puros, então não entra no pior caso de drawdown por losses.
                _gaf_ciclo_loss = g_mao0 + g_mao2
                _gaf_ciclos_ate_stop = (g_stop / _gaf_ciclo_loss) if _gaf_ciclo_loss > 0 else 0
                # Buffer extra: o maior valor de mão isolada (cobre o caso de
                # o stop diário ser checado só DEPOIS do resultado — ver nota
                # em gaf_daily_stop_hit() no engine sobre o teto não ser exato).
                _gaf_maior_mao = max(g_mao0, g_mao1, g_mao2, g_mao3)
                min_bank = g_stop + _gaf_maior_mao
                details = (
                    f"MÃO 0: R${g_mao0:.2f}  MÃO 1: R${g_mao1:.2f}  "
                    f"MÃO 2: R${g_mao2:.2f}  MÃO 3: R${g_mao3:.2f}\n"
                    f"Pior ciclo de losses puros (0→2): R${_gaf_ciclo_loss:.2f} | "
                    f"~{_gaf_ciclos_ate_stop:.1f} ciclos até o Stop Loss\n"
                    f"Stop Loss diário configurado: R${g_stop:.2f}\n"
                    f"+ Buffer (maior mão isolada, MÃO 3): R${_gaf_maior_mao:.2f}\n"
                    f"⚠️ O Stop Loss é checado após cada resultado — pode ultrapassar "
                    f"o valor configurado em até uma mão inteira antes de parar."
                )

            if min_bank <= 0:
                return

            c   = self.colors
            bg  = c["bg_main"]
            bg_a = c["bg_card"]
            pri = c["primary"]
            txt = c["text_main"]
            warn_c = c["warning"]

            win = tk.Toplevel(self.root)
            win.title("💰 Banca Mínima Recomendada")
            win.geometry("400x300")
            win.configure(bg=bg)
            win.resizable(False, False)
            win.grab_set()

            tk.Frame(win, bg=pri, height=4).pack(fill="x")

            tk.Label(win, text="💰  BANCA MÍNIMA NECESSÁRIA",
                     font=("Segoe UI", 12, "bold"), bg=bg, fg=pri).pack(pady=(14, 2))
            tk.Label(win, text=f"Gestão: {mgmt}",
                     font=("Segoe UI", 9), bg=bg, fg=c["text_muted"]).pack()

            card = tk.Frame(win, bg=bg_a, padx=16, pady=12)
            card.pack(fill="x", padx=20, pady=10)

            tk.Label(card, text=f"${min_bank:.2f}",
                     font=("Segoe UI", 28, "bold"), bg=bg_a, fg=warn_c).pack(pady=(0, 6))

            tk.Label(card, text=details,
                     font=("Segoe UI", 9), bg=bg_a, fg=txt,
                     justify="left", anchor="w").pack(anchor="w")

            tk.Label(win,
                     text="⚠️  Este valor garante que, no pior cenário\n"
                          "(todos losses até o Stop Loss), a banca não\n"
                          "zerenão falte saldo para completar o ciclo.",
                     font=("Segoe UI", 8), bg=bg, fg=c["text_muted"],
                     justify="center").pack(pady=(0, 8))

            tk.Button(win, text="✕  Entendido", command=win.destroy,
                      bg=pri, fg="white", relief="flat", cursor="hand2",
                      font=("Segoe UI", 10, "bold"), padx=14, pady=6).pack(pady=(0, 14))

        except Exception:
            pass  # se algum campo for inválido, silencia

    # =========================================================================
    # TEMA
    # =========================================================================

    def _change_theme(self, event=None):
        theme = self.combo_theme.get()
        if theme in THEMES:
            self.current_theme = theme
            self.colors = dict(THEMES[theme])
            messagebox.showinfo("Tema", f"Tema '{theme}' será aplicado na próxima inicialização.")
            self.save_config()

    def _show_nonblocking_banner(self, text: str, color_key: str = "success", duration_ms: int = 5000):
        """Exibe um banner flutuante não-bloqueante que some automaticamente.
        FIX FREEZE-MSGBOX: substitui messagebox.showinfo/showwarning que bloqueiam
        o event loop inteiro enquanto o usuário não clicar em OK."""
        try:
            color = self.colors.get(color_key, self.colors.get("success", "#00e676"))
            banner = tk.Toplevel(self.root)
            banner.overrideredirect(True)
            banner.attributes("-topmost", True)
            banner.configure(bg=color)
            bw, bh = 380, 80
            sx = self.root.winfo_x() + self.root.winfo_width() // 2 - bw // 2
            sy = self.root.winfo_y() + self.root.winfo_height() // 2 - bh // 2
            banner.geometry(f"{bw}x{bh}+{sx}+{sy}")
            tk.Label(banner, text=text, bg=color, fg="white",
                     font=("Segoe UI", 12, "bold"), padx=12, pady=20).pack()
            # Clique no banner fecha imediatamente
            banner.bind("<Button-1>", lambda e: banner.destroy())
            banner.after(duration_ms, lambda: banner.destroy() if banner.winfo_exists() else None)
        except Exception:
            pass

    def _schedule_auto_close(self, reason: str, seconds: int = 5):
        """
        Exibe um banner flutuante com contagem regressiva e fecha o robô ao término.
        Não usa messagebox (que bloqueia o event loop) — usa root.after() puro.
        reason: "stop_win" ou "stop_loss"
        """
        is_win  = (reason == "stop_win")
        emoji   = "🏆" if is_win else "🛑"
        title   = "STOP WIN — META BATIDA!" if is_win else "STOP LOSS ATINGIDO!"
        color   = self.colors.get("success", "#00e676") if is_win else self.colors.get("danger", "#ff5252")
        level   = "SUCCESS" if is_win else "ERROR"

        self._append_log(f"{emoji} {title} — Encerrando o robô em {seconds}s...", level)

        # ── Banner flutuante centralizado ─────────────────────────────────────
        banner = tk.Toplevel(self.root)
        banner.overrideredirect(True)
        banner.attributes("-topmost", True)
        banner.configure(bg=color)

        # Centraliza na tela
        bw, bh = 380, 110
        sx = self.root.winfo_x() + self.root.winfo_width()  // 2 - bw // 2
        sy = self.root.winfo_y() + self.root.winfo_height() // 2 - bh // 2
        banner.geometry(f"{bw}x{bh}+{sx}+{sy}")

        tk.Label(banner, text=f"{emoji}  {title}",
                 bg=color, fg="white",
                 font=("Segoe UI", 13, "bold")).pack(pady=(18, 4))

        lbl_count = tk.Label(banner,
                             text=f"Fechando em {seconds}s...",
                             bg=color, fg="white",
                             font=("Segoe UI", 10))
        lbl_count.pack()

        tk.Button(banner, text="Fechar agora", relief="flat",
                  bg="white", fg=color,
                  font=("Segoe UI", 9, "bold"), cursor="hand2",
                  command=lambda: [banner.destroy(), self._on_close()]
                  ).pack(pady=(6, 0))

        # ── Contagem regressiva não-bloqueante ────────────────────────────────
        self._auto_close_cancelled = False

        def _tick(n):
            if self._auto_close_cancelled:
                return
            if not n:
                try: banner.destroy()
                except Exception: pass
                # "Fechar ao atingir Stop" tem prioridade máxima → fecha o programa
                _close_win  = getattr(self, "close_on_stop_win",  None)
                _close_loss = getattr(self, "close_on_stop_loss", None)
                _should_close = (
                    (reason == "stop_win"  and _close_win  and _close_win.get())  or
                    (reason == "stop_loss" and _close_loss and _close_loss.get())
                )
                if _should_close:
                    self._on_close()
                elif getattr(self, "_bg_active", False) or self.use_background_mode.get():
                    # Modo segundo plano ativo e sem fechar → volta a se ocultar
                    self._bg_active = True
                    self.root.withdraw()
                    self._show_bg_indicator()
                else:
                    self._on_close()
                return
            try:
                lbl_count.config(text=f"Fechando em {n}s...")
                self.root.after(1000, lambda: _tick(n - 1))
            except Exception:
                pass

        self.root.after(1000, lambda: _tick(seconds - 1))

    def _on_close(self):
        """Salva config de forma SÍNCRONA antes de fechar — evita perda de dados."""
        try:
            self.save_config(sync=True)   # sync=True: espera gravar antes de destruir
        except Exception:
            pass
        try:
            # Sinaliza engine para parar operações antes de encerrar o backend.
            if getattr(self, "is_running", False):
                self._send_cmd({"cmd": "STOP"})
                time.sleep(0.25)
            self._send_cmd({"cmd": "SHUTDOWN"})
        except Exception:
            pass
        try:
            proc = getattr(self, "_engine_proc", None)
            if proc is not None and proc.is_alive():
                proc.join(timeout=1.5)
                if proc.is_alive():
                    proc.terminate()
                    proc.join(timeout=1.0)
        except Exception:
            pass
        self.root.destroy()

    # =========================================================================
    # IMPORTAR / EXPORTAR CONFIG
    # =========================================================================

    def _export_config(self):
        path = filedialog.asksaveasfilename(
            defaultextension=".json",
            filetypes=[("JSON", "*.json")],
            title="Exportar Configuração")
        if not path:
            return
        try:
            config = self._collect_full_config()
            config.pop("password", None)  # segurança
            with open(path, "w", encoding="utf-8") as f:
                json.dump(config, f, indent=4)
            messagebox.showinfo("✅ Exportado", f"Configuração salva em:\n{path}")
        except Exception as e:
            messagebox.showerror("Erro", str(e))

    def _import_config(self):
        path = filedialog.askopenfilename(
            filetypes=[("JSON", "*.json")],
            title="Importar Configuração")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            self._apply_config_to_ui(cfg)
            messagebox.showinfo("✅ Importado", "Configuração carregada com sucesso!")
        except Exception as e:
            messagebox.showerror("Erro", str(e))

    def _apply_config_to_ui(self, cfg: dict):
        """Aplica um dicionário de config nos widgets da UI.
        Suporta tanto as chaves novas (tg_token/tg_chat_id) quanto as legadas
        (telegram_token/telegram_chat_id) para compatibilidade com configs antigas.
        """
        cfg = _sanitize_removed_features_config(cfg or {})
        def _set(widget, val):
            try:
                if isinstance(widget, ttk.Combobox):
                    widget.set(val)
                elif isinstance(widget, ttk.Entry):
                    widget.delete(0, tk.END)
                    widget.insert(0, str(val))
            except Exception:
                pass

        def _bool(var, val):
            try:
                var.set(bool(val))
            except Exception:
                pass

        # ── Conexão ──────────────────────────────────────────────────────────
        _set(self.entry_email,  cfg.get("email",        ""))
        _set(self.entry_pass,   cfg.get("password",     ""))
        _set(self.combo_account, cfg.get("account_type", "PRACTICE"))
        if hasattr(self, "combo_broker"):
            _set(self.combo_broker, cfg.get("broker", "IQ Option"))
            if hasattr(self, "_lbl_email_var"):
                self._lbl_email_var.set(self._email_label_for(cfg.get("broker", "IQ Option")))

        # Telegram — suporta chave nova e legada
        tg_tok  = cfg.get("tg_token") or cfg.get("telegram_token",  "")
        tg_chat = cfg.get("tg_chat_id") or cfg.get("telegram_chat_id", "")
        _set(self.entry_tg_token, tg_tok)
        _set(self.entry_tg_chat,  tg_chat)
        if hasattr(self, "entry_ntfy_topic"):
            _set(self.entry_ntfy_topic, cfg.get("ntfy_topic", ""))

        # ── Estratégia ───────────────────────────────────────────────────────
        _set(self.entry_amount,            cfg.get("amount",           "2.0"))
        # Juros compostos — restaura checkboxes e labels dinâmicos
        try:
            self.amount_pct.set(bool(cfg.get("amount_pct", False)))
            self.stop_win_pct.set(bool(cfg.get("stop_win_pct", False)))
            self.stop_loss_pct.set(bool(cfg.get("stop_loss_pct", False)))
            if hasattr(self, "_lbl_amount_var"):
                self._lbl_amount_var.set("% da Banca:" if self.amount_pct.get() else "Valor Entrada ($):")
                self._lbl_amount_hint.config(text="ex: 3  →  3% da banca" if self.amount_pct.get() else "")
            if hasattr(self, "_lbl_sw_var"):
                self._lbl_sw_var.set("% Stop Win:" if self.stop_win_pct.get() else "Stop Win ($):")
                self._lbl_sw_hint.config(text="ex: 5  →  5% da banca" if self.stop_win_pct.get() else "")
            if hasattr(self, "_lbl_sl_var"):
                self._lbl_sl_var.set("% Stop Loss:" if self.stop_loss_pct.get() else "Stop Loss ($):")
                self._lbl_sl_hint.config(text="ex: 40  →  40% da banca" if self.stop_loss_pct.get() else "")
        except Exception:
            pass
        # ── Stop Win Adaptativo ───────────────────────────────────────────────
        try:
            self.use_adaptive_stop_win.set(bool(cfg.get("use_adaptive_stop_win", False)))
            self._on_adaptive_sw_toggle()
            saved_tiers = cfg.get("adaptive_sw_tiers", [])
            for i, (e_ops, e_wr, e_val) in enumerate(getattr(self, "_adpsw_tier_entries", [])):
                if i < len(saved_tiers):
                    t = saved_tiers[i]
                    e_ops.delete(0, "end"); e_ops.insert(0, t.get("min_ops", "6"))
                    e_wr.delete(0, "end");  e_wr.insert(0,  t.get("wr_below", ""))
                    e_val.delete(0, "end"); e_val.insert(0, t.get("new_sw", ""))
        except Exception:
            pass
        _set(self.combo_timeframe,         cfg.get("timeframe",        "1 min (60s)"))
        _set(self.combo_strategy,          cfg.get("strategy",         "MHI (Minoria)"))
        _set(self.entry_stop_win,          cfg.get("stop_win",         "50.0"))
        _set(self.entry_stop_loss,         cfg.get("stop_loss",        "50.0"))
        _set(self.entry_min_payout,        cfg.get("min_payout",       "80"))
        _set(self.combo_management,        _sanitize_management_name(cfg.get("management", "Martingale")))
        _set(self.combo_market_type,       cfg.get("market_type",      "Ambos"))
        if hasattr(self, "var_asset_limiter"):
            self.var_asset_limiter.set(bool(cfg.get("use_asset_limiter", False)))
        if hasattr(self, "entry_asset_limit"):
            self.entry_asset_limit.delete(0, "end")
            self.entry_asset_limit.insert(0, cfg.get("asset_limit", "10"))
        if hasattr(self, "var_top_assets_auto"):
            self.var_top_assets_auto.set(bool(cfg.get("use_top_assets_filter", False)))
        if hasattr(self, "entry_top_assets_after_ops"):
            self.entry_top_assets_after_ops.delete(0, "end")
            self.entry_top_assets_after_ops.insert(0, cfg.get("top_assets_after_ops", "30"))
        if hasattr(self, "entry_top_assets_min_wr"):
            self.entry_top_assets_min_wr.delete(0, "end")
            self.entry_top_assets_min_wr.insert(0, cfg.get("top_assets_min_wr", "70"))
        if hasattr(self, "entry_top_assets_min_assets"):
            self.entry_top_assets_min_assets.delete(0, "end")
            self.entry_top_assets_min_assets.insert(0, cfg.get("top_assets_min_assets", "20"))
        if hasattr(self, "_intel_top_var"):
            self._intel_top_var.set(str(cfg.get("top_assets_min_assets", "20")))
        if hasattr(self, "var_asset_ban"):
            self.var_asset_ban.set(bool(cfg.get("use_asset_ban", False)))
        if hasattr(self, "entry_ban_losses"):
            self.entry_ban_losses.delete(0, "end")
            self.entry_ban_losses.insert(0, cfg.get("ban_losses", "3"))
        if hasattr(self, "combo_ban_duration"):
            self.combo_ban_duration.set(cfg.get("ban_duration", "15 min"))
        # Whitelist de ativos
        if hasattr(self, "var_asset_whitelist"):
            self.var_asset_whitelist.set(bool(cfg.get("use_asset_whitelist", False)))
        if hasattr(self, "txt_asset_whitelist"):
            try:
                _wl_str = cfg.get("asset_whitelist_str", "")
                # Backward compat: se vier como lista no campo asset_whitelist
                if not _wl_str and isinstance(cfg.get("asset_whitelist"), list):
                    _wl_str = ", ".join(cfg["asset_whitelist"])
                self._whitelist_set_text(_wl_str)
                self._whitelist_validate(silent=True)
            except Exception:
                pass
        # Blacklist de ativos
        if hasattr(self, "var_asset_blacklist"):
            self.var_asset_blacklist.set(bool(cfg.get("use_asset_blacklist", False)))
        if hasattr(self, "txt_asset_blacklist"):
            try:
                _bl_str = cfg.get("asset_blacklist_str", "")
                if not _bl_str and isinstance(cfg.get("asset_blacklist"), list):
                    _bl_str = ", ".join(cfg["asset_blacklist"])
                self._blacklist_set_text(_bl_str)
                self._blacklist_validate(silent=True)
            except Exception:
                pass
        _set(self.entry_delay,             cfg.get("entry_delay",      "0.0"))

        # ── Gestão de Banca ──────────────────────────────────────────────────
        _set(self.entry_martingale_factor, cfg.get("martingale_factor",  "2.0"))
        _set(self.entry_martingale_levels, cfg.get("martingale_levels",  "2"))
        try:
            if hasattr(self, "use_mart_recovery"):
                self.use_mart_recovery.set(cfg.get("use_mart_recovery", False))
                self._on_mart_recovery_toggle()
        except Exception: pass
        try: _set(self.entry_mart_rec_from, str(cfg.get("mart_recovery_from_gale", "2")))
        except Exception: pass
        try: _set(self.entry_soros_levels,      cfg.get("soros_levels",           "3"))
        except Exception: pass
        try: _set(self.entry_hia_blocks,         cfg.get("hybrid_ai_blocks",              "3"))
        except Exception: pass
        try:
            if hasattr(self, "use_hia_ai"):
                self.use_hia_ai.set(cfg.get("hybrid_ai_use_ai", True))
        except Exception: pass
        try: _set(self.entry_hia_tier1_prob,     cfg.get("hybrid_ai_tier1_min_prob",      "60"))
        except Exception: pass
        try: _set(self.entry_hia_tier1_factor,   cfg.get("hybrid_ai_tier1_factor",        "1.2"))
        except Exception: pass
        try: _set(self.entry_hia_tier2_prob,     cfg.get("hybrid_ai_tier2_min_prob",      "75"))
        except Exception: pass
        try: _set(self.entry_hia_tier2_factor,   cfg.get("hybrid_ai_tier2_factor",        "1.5"))
        except Exception: pass
        try: _set(self.entry_hia_tier3_prob,     cfg.get("hybrid_ai_tier3_min_prob",      "90"))
        except Exception: pass
        try: _set(self.entry_hia_soros_wr,       cfg.get("hybrid_ai_soros_min_winrate",   "60"))
        except Exception: pass
        try: _set(self.entry_hia_tighten_pct,    cfg.get("hybrid_ai_tighten_at_pct",      "70"))
        except Exception: pass
        try: _set(self.entry_hia_tighten_factor, cfg.get("hybrid_ai_tighten_factor",      "0.5"))
        except Exception: pass
        try: _set(self.entry_hia_max_losses,     cfg.get("hybrid_ai_max_consec_losses",   "4"))
        except Exception: pass
        try:
            if hasattr(self, "use_hia_pause_on_max_losses"):
                self.use_hia_pause_on_max_losses.set(cfg.get("hybrid_ai_pause_on_max_losses", True))
        except Exception: pass
        try:
            if hasattr(self, "use_hia_lock"):
                self.use_hia_lock.set(cfg.get("hybrid_ai_lock_enabled", False))
        except Exception: pass
        try: _set(self.entry_hia_lock_pct,       cfg.get("hybrid_ai_lock_pct",             "50"))
        except Exception: pass
        try: _set(self.entry_fx2_limit_wins,    cfg.get("fx2_limit_wins",          "4"))
        except Exception: pass
        try: _set(self.entry_fx2_limit_losses,  cfg.get("fx2_limit_losses",        "2"))
        except Exception: pass
        except Exception: pass
        try: _set(self.entry_recovery_cycles,   cfg.get("recovery_cycles_count",  "2"))
        except Exception: pass

        # Masaniello
        try: _set(self.entry_masa_wins,       cfg.get("masaniello_wins",       "6"))
        except Exception: pass
        try: _set(self.entry_masa_total,      cfg.get("masaniello_total",      "10"))
        except Exception: pass
        try: _set(self.entry_masa_capital,    cfg.get("masaniello_capital",    "100"))
        except Exception: pass
        try: _set(self.entry_masa_payout,     cfg.get("masaniello_payout",     "80"))
        except Exception: pass
        try: _set(self.combo_masa_protection, cfg.get("masaniello_protection", "Conservador"))
        except Exception: pass
        try:
            if hasattr(self, "var_masa_guard"):
                self.var_masa_guard.set(bool(cfg.get("masaniello_guard_enabled", False)))
        except Exception: pass
        try: _set(self.entry_masa_guard_losses, cfg.get("masaniello_guard_loss_streak", "4"))
        except Exception: pass
        try: _set(self.entry_masa_guard_top_n, cfg.get("masaniello_guard_top_n", "2"))
        except Exception: pass
        try: _set(self.entry_masa_guard_min_ops, cfg.get("masaniello_guard_min_ops", "2"))
        except Exception: pass
        try: _set(self.entry_masa_guard_bt_candles, cfg.get("masaniello_guard_bt_candles", "100"))
        except Exception: pass
        try: _set(self.entry_masa_guard_anti_loop, cfg.get("masaniello_guard_anti_loop_min", "5"))
        except Exception: pass
        try: _set(self.entry_masa_guard_expand_top, cfg.get("masaniello_guard_expand_top_n", "5"))
        except Exception: pass
        try: _set(self.entry_masa_guard_pause, cfg.get("masaniello_guard_pause_min", "10"))
        except Exception: pass
        try:
            if hasattr(self, "prometheus_instant_gale"):
                self.prometheus_instant_gale.set(cfg.get("prometheus_instant_gale", False))
        except Exception: pass

        # ── Sessão / Filtros ─────────────────────────────────────────────────
        _set(self.entry_duration,   cfg.get("session_duration", "60"))
        try: _set(self.entry_conf_period, cfg.get("confluence_period", "14"))
        except Exception: pass
        try: _set(self.entry_doji_max,    cfg.get("doji_max", "2"))
        except Exception: pass
        # Restaura configurações por confluência
        try:
            _saved_cc = cfg.get("confluence_configs", {})
            for key, widget in self._conf_cfg_widgets.items():
                if key in _saved_cc:
                    try:
                        widget.delete(0, "end")
                        widget.insert(0, str(_saved_cc[key]))
                    except Exception:
                        pass
        except Exception:
            pass

        # ── Checkboxes / BooleanVars ─────────────────────────────────────────
        _bool(self.use_cataloger,          cfg.get("use_cataloger",          False))
        _bool(self.use_best_signal_selection, cfg.get("use_best_signal_selection", False))
        _bool(self.use_strategy_switch,    cfg.get("use_strategy_switch",    False))
        try:
            if hasattr(self, "combo_sw_strat_b"):
                _set(self.combo_sw_strat_b, cfg.get("strategy_switch_b"))
            if hasattr(self, "entry_sw_ops"):
                self.entry_sw_ops.delete(0, "end")
                self.entry_sw_ops.insert(0, str(cfg.get("strategy_switch_ops", "5")))
            if hasattr(self, "entry_sw_wr"):
                self.entry_sw_wr.delete(0, "end")
                self.entry_sw_wr.insert(0, str(cfg.get("strategy_switch_wr", "50")))
            self._on_sw_toggle()
            # Restaura confluências da estratégia B
            if hasattr(self, 'lst_sw_b_confluence'):
                self.lst_sw_b_confluence.selection_clear(0, 'end')
                _sw_b_saved = cfg.get('sw_b_confluences_list', [])
                for i in range(self.lst_sw_b_confluence.size()):
                    if self.lst_sw_b_confluence.get(i) in _sw_b_saved:
                        self.lst_sw_b_confluence.selection_set(i)
            # Restaura filtros da estratégia B
            if hasattr(self, 'sw_b_use_trend_filter'):
                _bool(self.sw_b_use_trend_filter,   cfg.get('sw_b_use_trend_filter',   False))
                _bool(self.sw_b_use_doji_filter,    cfg.get('sw_b_use_doji_filter',    False))
                _bool(self.sw_b_use_rate_filter,    False)
                _bool(self.sw_b_use_balance_filter, cfg.get('sw_b_use_balance_filter', False))
                _bool(self.sw_b_use_spike_filter,   cfg.get('sw_b_use_spike_filter',   False))
        except Exception:
            pass
        _bool(self.use_rate_filter,        False)
        _bool(self.use_trend_filter,       cfg.get("use_trend_filter",       False))
        _bool(self.use_strong_trend_filter, cfg.get("use_strong_trend_filter", False))
        _bool(self.use_pre_backtest,       cfg.get("use_pre_backtest",       False))
        _bool(self.use_realtime_payout,    cfg.get("use_realtime_payout",    False))
        _bool(self.use_remote_control,     cfg.get("use_remote_control",     False))
        _bool(self.mute_system_alerts,     cfg.get("mute_system_alerts",     False))
        _bool(self.send_entry_chart,       cfg.get("send_entry_chart",       False))
        _bool(self.use_auto_ia,            cfg.get("use_auto_ia",            False))
        _bool(self.use_atomic_clock,       cfg.get("use_atomic_clock",       False))
        _bool(self.use_market_thermometer, cfg.get("use_market_thermometer", False))
        _bool(self.use_doji_filter,        cfg.get("use_doji_filter",        False))
        _bool(self.use_candle_balance_filter, cfg.get("use_candle_balance_filter", False))
        _bool(self.use_spike_filter,       cfg.get("use_spike_filter",       False))
        try:
            if hasattr(self, "use_quality_filter"):
                self.use_quality_filter.set(bool(cfg.get("use_quality_filter", True)))
            if hasattr(self, "qf_block_synthetic"):
                self.qf_block_synthetic.set(bool(cfg.get("qf_block_synthetic", True)))
            if hasattr(self, "qf_block_exotic_fx"):
                self.qf_block_exotic_fx.set(bool(cfg.get("qf_block_exotic_fx", True)))
            if hasattr(self, "qf_block_meme_crypto"):
                self.qf_block_meme_crypto.set(bool(cfg.get("qf_block_meme_crypto", True)))
            if hasattr(self, "qf_block_us_stocks_hours"):
                self.qf_block_us_stocks_hours.set(bool(cfg.get("qf_block_us_stocks_hours", True)))
            if hasattr(self, "_qf_update_state_fn"):
                self._qf_update_state_fn()  # FIX CLOSURE-RESTORE: closure salva em self
        except Exception:
            pass
        try:
            if hasattr(self, "entry_spike_mult"):
                self.entry_spike_mult.delete(0, "end")
                self.entry_spike_mult.insert(0, str(cfg.get("spike_filter_mult", "3.0")))
        except Exception: pass
        try:
            if hasattr(self, "use_living_brain"):
                self.use_living_brain.set(bool(cfg.get("use_living_brain", True)))
            if hasattr(self, "use_living_brain_shadow"):
                self.use_living_brain_shadow.set(bool(cfg.get("living_brain_shadow_enabled", True)))
            if hasattr(self, "use_living_brain_regime"):
                self.use_living_brain_regime.set(bool(cfg.get("living_brain_regime_enabled", True)))
            if hasattr(self, "use_living_brain_masa_pressure"):
                self.use_living_brain_masa_pressure.set(bool(cfg.get("living_brain_masa_pressure", True)))
            if hasattr(self, "entry_living_brain_block_risk"):
                _set(self.entry_living_brain_block_risk, cfg.get("living_brain_block_risk", "78"))
            if hasattr(self, "entry_living_brain_warn_risk"):
                _set(self.entry_living_brain_warn_risk, cfg.get("living_brain_warn_risk", "62"))
            if hasattr(self, "entry_living_brain_min_ops"):
                _set(self.entry_living_brain_min_ops, cfg.get("living_brain_min_ops", "3"))
            if hasattr(self, "entry_living_brain_horizon"):
                _set(self.entry_living_brain_horizon, cfg.get("living_brain_horizon_h", "24"))
            if hasattr(self, "entry_living_brain_pattern_pause"):
                _set(self.entry_living_brain_pattern_pause, cfg.get("living_brain_pattern_pause_min", "10"))
        except Exception:
            pass
        try:
            if hasattr(self, "entry_strong_trend_adx"):
                self.entry_strong_trend_adx.delete(0, "end")
                self.entry_strong_trend_adx.insert(0, str(cfg.get("strong_trend_adx_min", "22")))
        except Exception: pass
        # ── ICO ──────────────────────────────────────────────────────────────
        try:
            self.use_otc_ico.set(bool(cfg.get("use_otc_ico", False)))
            self._on_ico_toggle()
            if hasattr(self, "entry_ico_threshold"):
                self.entry_ico_threshold.delete(0, "end")
                self.entry_ico_threshold.insert(0, str(cfg.get("ico_threshold", "0.62")))
        except Exception: pass
        # ── Filtro de Desvio de Preço ───────────────────────────────────────
        try:
            self.filtrar_desvio_preco.set(bool(cfg.get("filtrar_desvio_preco", False)))
            self._on_desvio_preco_toggle()
            if hasattr(self, "entry_desvio_zscore"):
                self.entry_desvio_zscore.delete(0, "end")
                self.entry_desvio_zscore.insert(0, str(cfg.get("desvio_preco_zscore_max", "3.0")))
            if hasattr(self, "entry_desvio_janela"):
                self.entry_desvio_janela.delete(0, "end")
                self.entry_desvio_janela.insert(0, str(cfg.get("desvio_preco_janela", "50")))
        except Exception: pass
        # ── Validação por IA externa (LLM) ──────────────────────────────────
        try:
            self.use_ai_validation.set(bool(cfg.get("use_ai_validation", False)))
            self._on_ai_validation_toggle()
            _bool(self.ai_fail_open, cfg.get("ai_fail_open", True))

            # ── Cadeia de fallback (Groq/Gemini/Z.ai) ────────────────────────
            # FIX MULTI-CHAVE: antes usava um dict {provider: item} que só
            # guardava a ÚLTIMA ocorrência de cada provedor na lista — com
            # 2 chaves do mesmo provedor (Groq #1 e #2), a 1ª chave salva
            # se perdia ao recarregar a config. Agora agrupa em LISTAS por
            # provedor e usa [0]=primária, [1]=secundária.
            _providers = cfg.get("ai_providers") or []
            _prov_lists = {}
            for _p in _providers:
                if isinstance(_p, dict):
                    _prov_lists.setdefault(_p.get("provider"), []).append(_p)
            _legacy_provider = str(cfg.get("ai_provider", "groq") or "groq").strip().lower()

            _grq_list = _prov_lists.get("groq", [])
            _grq = _grq_list[0] if _grq_list else None
            _grq2 = _grq_list[1] if len(_grq_list) > 1 else None
            if hasattr(self, "ai_groq_enabled"):
                self.ai_groq_enabled.set(bool(_grq_list) if _providers else (_legacy_provider == "groq"))
            if hasattr(self, "combo_ai_model"):
                self.combo_ai_model.set(str(
                    (_grq or {}).get("model") or cfg.get("ai_model", "openai/gpt-oss-20b")))
            if hasattr(self, "entry_ai_api_key"):
                self.entry_ai_api_key.delete(0, "end")
                self.entry_ai_api_key.insert(0, str(
                    (_grq or {}).get("api_key") or (
                        cfg.get("ai_api_key", "") if (not _providers or _legacy_provider == "groq") else "")))
            if hasattr(self, "entry_ai_api_key_2"):
                self.entry_ai_api_key_2.delete(0, "end")
                self.entry_ai_api_key_2.insert(0, str(
                    (_grq2 or {}).get("api_key") or cfg.get("ai_api_key_2", "")))

            _gem_list = _prov_lists.get("gemini", [])
            _gem = _gem_list[0] if _gem_list else None
            _gem2 = _gem_list[1] if len(_gem_list) > 1 else None
            if hasattr(self, "ai_gemini_enabled"):
                self.ai_gemini_enabled.set(bool(_gem_list) if _providers else (_legacy_provider == "gemini"))
            if hasattr(self, "entry_ai_gemini_api_key"):
                self.entry_ai_gemini_api_key.delete(0, "end")
                self.entry_ai_gemini_api_key.insert(0, str(
                    (_gem or {}).get("api_key") or cfg.get("ai_gemini_api_key", "") or (
                        cfg.get("ai_api_key", "") if (not _providers and _legacy_provider == "gemini") else "")))
            if hasattr(self, "entry_ai_gemini_api_key_2"):
                self.entry_ai_gemini_api_key_2.delete(0, "end")
                self.entry_ai_gemini_api_key_2.insert(0, str(
                    (_gem2 or {}).get("api_key") or cfg.get("ai_gemini_api_key_2", "")))

            _zai_list = _prov_lists.get("zai", [])
            _zai = _zai_list[0] if _zai_list else None
            _zai2 = _zai_list[1] if len(_zai_list) > 1 else None
            if hasattr(self, "ai_zai_enabled"):
                self.ai_zai_enabled.set(bool(_zai_list))
            if hasattr(self, "combo_ai_zai_model"):
                self.combo_ai_zai_model.set(str(
                    (_zai or {}).get("model") or cfg.get("ai_zai_model", "glm-4.5-flash")))
            if hasattr(self, "entry_ai_zai_api_key"):
                self.entry_ai_zai_api_key.delete(0, "end")
                self.entry_ai_zai_api_key.insert(0, str(
                    (_zai or {}).get("api_key") or cfg.get("ai_zai_api_key", "")))
            if hasattr(self, "entry_ai_zai_api_key_2"):
                self.entry_ai_zai_api_key_2.delete(0, "end")
                self.entry_ai_zai_api_key_2.insert(0, str(
                    (_zai2 or {}).get("api_key") or cfg.get("ai_zai_api_key_2", "")))

            if hasattr(self, "entry_ai_min_confidence"):
                self.entry_ai_min_confidence.delete(0, "end")
                self.entry_ai_min_confidence.insert(0, str(cfg.get("ai_min_confidence", "50")))
            if hasattr(self, "entry_ai_timeout"):
                self.entry_ai_timeout.delete(0, "end")
                self.entry_ai_timeout.insert(0, str(cfg.get("ai_timeout", "4.0")))
        except Exception: pass
        # ── ICO IA 2.0 ────────────────────────────────────────────────────────
        try:
            self.use_ico_ai.set(bool(cfg.get("use_ico_ai", False)))
            self._on_ico_ai_toggle()
            _bool(self.ico_ai_block_bait,       cfg.get("ico_ai_block_bait",        True))
            _bool(self.ico_ai_block_hostile,    cfg.get("ico_ai_block_hostile_wick", True))
            _bool(self.ico_ai_block_weak_close, cfg.get("ico_ai_block_weak_close",  True))
            _bool(self.ico_ai_use_memory,       cfg.get("ico_ai_use_memory",         True))
            if hasattr(self, "entry_ico_ai_thr_high"):
                self.entry_ico_ai_thr_high.delete(0, "end")
                self.entry_ico_ai_thr_high.insert(0, str(cfg.get("ico_ai_thr_high_stake", "0.75")))
            if hasattr(self, "entry_ico_ai_max_trap"):
                self.entry_ico_ai_max_trap.delete(0, "end")
                self.entry_ico_ai_max_trap.insert(0, str(cfg.get("ico_ai_max_trap_risk", "60")))
            if hasattr(self, "entry_ico_ai_min_trust"):
                self.entry_ico_ai_min_trust.delete(0, "end")
                self.entry_ico_ai_min_trust.insert(0, str(cfg.get("ico_ai_min_trust", "45")))
        except Exception: pass
        _bool(self.use_multi_timeframe,    cfg.get("use_multi_timeframe",    False))
        _bool(self.stop_only_profit,       cfg.get("stop_only_profit",       False))
        _bool(self.use_news_filter,        cfg.get("use_news_filter",        False))
        try:
            if hasattr(self, "var_global_loss_pause"):
                self.var_global_loss_pause.set(bool(cfg.get("use_global_loss_pause", False)))
            if hasattr(self, "entry_global_loss_pause_streak"):
                _set(self.entry_global_loss_pause_streak, cfg.get("global_loss_pause_streak", "3"))
            if hasattr(self, "entry_global_loss_pause_minutes"):
                _set(self.entry_global_loss_pause_minutes, cfg.get("global_loss_pause_minutes", "20"))
        except Exception:
            pass
        _bool(self.use_recovery_cycles,    cfg.get("use_recovery_cycles",    False))
        _bool(self.use_session_duration,   cfg.get("use_session_duration",   True))
        _bool(self.surf_flag_pattern,      cfg.get("surf_flag_pattern",      False))
        _bool(self.surf_breakout_confirm,  cfg.get("surf_breakout_confirm",  False))
        _bool(self.surf_tweezer_bonus,     cfg.get("surf_tweezer_bonus",     False))
        _bool(self.use_daily_report,       cfg.get("use_daily_report",       False))
        _bool(self.use_ttz_autopause,      cfg.get("use_ttz_autopause",      False))
        _bool(self.use_scheduler,          cfg.get("use_scheduler",          False))
        _bool(self.use_pin_lock,           cfg.get("use_pin_lock",           False))
        # FIX UI-LITE: restaura toggle de painéis em tempo real (default: False)
        if hasattr(self, "ui_panels_enabled"):
            _bool(self.ui_panels_enabled,  cfg.get("ui_panels_enabled",      False))
        _bool(self.ttz_block_red,          cfg.get("ttz_block_red",          True))
        _bool(self.ttz_block_orange,       cfg.get("ttz_block_orange",       True))
        _bool(self.ttz_block_yellow,       cfg.get("ttz_block_yellow",       False))
        _bool(self.ttz_block_green,        cfg.get("ttz_block_green",        False))
        try:
            self.close_on_stop_win.set(bool(cfg.get("close_on_stop_win",  False)))
            self.close_on_stop_loss.set(bool(cfg.get("close_on_stop_loss", False)))
        except Exception:
            pass
        try:
            self.stop_loss_lock_enabled.set(bool(cfg.get("stop_loss_lock_enabled", True)))
        except Exception:
            pass

        # ── StringVars ───────────────────────────────────────────────────────
        try: self.daily_report_time.set(cfg.get("daily_report_time",    "23:55"))
        except Exception: pass
        try: self.scheduler_start_time.set(cfg.get("scheduler_start_time", "09:00"))
        except Exception: pass
        try: self.use_background_mode.set(bool(cfg.get("use_background_mode", False)))
        except Exception: pass
        try: self.app_pin.set(cfg.get("app_pin", ""))
        except Exception: pass

        # ── Confluências selecionadas ────────────────────────────────────────
        try:
            saved_confs = cfg.get("confluences_list", [])
            self.lst_confluence.selection_clear(0, tk.END)
            for i in range(self.lst_confluence.size()):
                if self.lst_confluence.get(i) in saved_confs:
                    self.lst_confluence.selection_set(i)
        except Exception:
            pass

        self._on_mgmt_change()

        # FIT: restaura campos e mostra/esconde painel
        try:
            self.entry_fit_fast.delete(0, tk.END);   self.entry_fit_fast.insert(0,   cfg.get("fit_ma_fast", "1"))
            self.entry_fit_slow.delete(0, tk.END);   self.entry_fit_slow.insert(0,   cfg.get("fit_ma_slow", "34"))
            self.entry_fit_signal.delete(0, tk.END); self.entry_fit_signal.insert(0, cfg.get("fit_signal",  "5"))
        except Exception:
            pass

        # FIT V2: restaura campos
        try:
            # BUSTERS
            if hasattr(self, "entry_busters_f1_limit"):
                _set(self.entry_busters_f1_limit, cfg.get("busters_f1_limit", "17.00"))
            if hasattr(self, "entry_busters_f3_recovery_pct"):
                _set(self.entry_busters_f3_recovery_pct, cfg.get("busters_f3_recovery_pct", "50"))
            if hasattr(self, "var_busters_guard_enabled"):
                _guard_enabled = cfg.get("busters_guard_enabled", True)
                if isinstance(_guard_enabled, str):
                    _guard_enabled = _guard_enabled.strip().lower() in ("1", "true", "yes", "on", "sim", "ativo")
                self.var_busters_guard_enabled.set(bool(_guard_enabled))
            if hasattr(self, "entry_busters_guard_loss_limit"):
                _set(self.entry_busters_guard_loss_limit, cfg.get("busters_guard_loss_limit", "2"))
            if hasattr(self, "entry_busters_guard_min_stake"):
                _set(self.entry_busters_guard_min_stake, cfg.get("busters_guard_min_stake", "2.00"))
            if hasattr(self, "entry_busters_guard_win_target"):
                _set(self.entry_busters_guard_win_target, cfg.get("busters_guard_win_target", "2"))
            if hasattr(self, "var_busters_progressive"):
                self.var_busters_progressive.set(bool(cfg.get("busters_progressive_enabled", False)))
            if hasattr(self, "entry_busters_progressive_mult"):
                _set(self.entry_busters_progressive_mult, cfg.get("busters_progressive_mult", "2.0"))
            if hasattr(self, "entry_busters_progressive_max"):
                _set(self.entry_busters_progressive_max, cfg.get("busters_progressive_max_entries", "4"))
            if hasattr(self, "var_busters_auto_cycle"):
                self.var_busters_auto_cycle.set(bool(cfg.get("busters_auto_cycle", False)))
            if hasattr(self, "var_busters_same_asset"):
                self.var_busters_same_asset.set(bool(cfg.get("busters_same_asset", False)))
            def _rt_set(attr, key, default):
                e = getattr(self, attr, None)
                if e:
                    e.delete(0, tk.END)
                    e.insert(0, cfg.get(key, default))
            _rt_set("entry_regenesis_recovery_pct", "regenesis_recovery_pct", "100")
            _rt_set("entry_regenesis_test_stake", "regenesis_test_stake", "2.00")
            _rt_set("entry_regenesis_test_ops", "regenesis_test_ops", "10")
            _rt_set("entry_regenesis_start_losses", "regenesis_start_after_losses", "3")
            _rt_set("entry_regenesis_min_wr", "regenesis_min_wr", "55")
            _rt_set("entry_regenesis_min_ops", "regenesis_min_ops", "2")
            _rt_set("entry_regenesis_top_n", "regenesis_top_n", "4")
            _rt_set("entry_regenesis_caution_pct", "regenesis_caution_recovery_pct", "50")
            _rt_set("entry_regenesis_caution_ops", "regenesis_caution_test_ops", "10")
            _rt_set("entry_regenesis_max_mult", "regenesis_max_stake_mult", "5")
            _rt_set("entry_orion_probe_stake", "orion_probe_stake", "2.00")
            _rt_set("entry_orion_probe_ops", "orion_probe_ops", "12")
            _rt_set("entry_orion_top_n", "orion_top_n", "3")
            _rt_set("entry_orion_min_asset_ops", "orion_min_asset_ops", "3")
            _rt_set("entry_orion_min_asset_wr", "orion_min_asset_wr", "65")
            _rt_set("entry_orion_recovery_pct", "orion_recovery_pct", "30")
            _rt_set("entry_orion_turbo_recovery_pct", "orion_turbo_recovery_pct", "60")
            _rt_set("entry_orion_critical_debt_pct", "orion_critical_debt_pct", "45")
            _rt_set("entry_orion_max_mult", "orion_max_stake_mult", "6")
            _rt_set("entry_orion_max_burst", "orion_max_burst_wins", "2")
            _rt_set("entry_orion_freeze_ops", "orion_freeze_ops", "2")
            _rt_set("entry_orion_debt_probe_max", "orion_debt_probe_max", "3")
            _rt_set("entry_orion_fallback_wr", "orion_fallback_wr", "50")
            _rt_set("entry_orion_hybrid_cycle_trades", "orion_hybrid_cycle_trades", "6")
            _rt_set("entry_orion_hybrid_target_wins", "orion_hybrid_target_wins", "4")
            _rt_set("entry_orion_hybrid_recovery_pct", "orion_hybrid_recovery_pct", "30")
            _rt_set("entry_orion_hybrid_turbo_pct", "orion_hybrid_turbo_pct", "50")
            _rt_set("entry_orion_hybrid_soros_steps", "orion_hybrid_soros_steps", "2")
            _rt_set("entry_orion_hybrid_soros_reinvest_pct", "orion_hybrid_soros_reinvest_pct", "70")
            _rt_set("entry_orion_hybrid_micro_gales", "orion_hybrid_micro_gales", "1")
            _rt_set("entry_orion_hybrid_micro_gale_mult", "orion_hybrid_micro_gale_mult", "1.45")
            _rt_set("entry_orion_hybrid_stop_buffer", "orion_hybrid_stop_buffer_pct", "92")
            if hasattr(self, "var_orion_hybrid_busters_boost"):
                _bool(self.var_orion_hybrid_busters_boost, cfg.get("orion_hybrid_busters_boost", True))
            if hasattr(self, "var_hydra_auto_cycle"):
                self.var_hydra_auto_cycle.set(bool(cfg.get("hydra_auto_cycle", False)))
            if hasattr(self, "entry_titan_lento"):
                self.entry_titan_lento.delete(0, "end")
                self.entry_titan_lento.insert(0, cfg.get("titan_lento_losses", "3"))
            if hasattr(self, "entry_titan_critico"):
                self.entry_titan_critico.delete(0, "end")
                self.entry_titan_critico.insert(0, cfg.get("titan_critico_losses", "5"))
            if hasattr(self, "entry_titan_turbo"):
                self.entry_titan_turbo.delete(0, "end")
                self.entry_titan_turbo.insert(0, cfg.get("titan_turbo_wins", "2"))
            if hasattr(self, "entry_titan_timeout"):
                self.entry_titan_timeout.delete(0, "end")
                self.entry_titan_timeout.insert(0, cfg.get("titan_timeout_min", "10"))
            if hasattr(self, "var_titan_profit_lock"):
                self.var_titan_profit_lock.set(bool(cfg.get("titan_profit_lock", True)))
            for _attr, _key, _def in [
                ("entry_titan_trig1", "titan_lock_trig1", "50"),
                ("entry_titan_trig2", "titan_lock_trig2", "75"),
                ("entry_titan_trig3", "titan_lock_trig3", "100"),
                ("entry_titan_piso1", "titan_lock_piso1", "25"),
                ("entry_titan_piso2", "titan_lock_piso2", "50"),
                ("entry_titan_piso3", "titan_lock_piso3", "70"),
            ]:
                _w = getattr(self, _attr, None)
                if _w:
                    _w.delete(0, "end")
                    _w.insert(0, cfg.get(_key, _def))

            for _attr, _key, _def in [
                ("entry_gaf_mao0",       "gaf_unidade_base",     "4.00"),
                ("entry_gaf_mao1",       "gaf_mao1_valor",       "5.72"),
                ("entry_gaf_mao2",       "gaf_mao2_valor",       "6.32"),
                ("entry_gaf_mao3",       "gaf_mao3_valor",       "10.63"),
                ("entry_gaf_payout_min", "gaf_payout_minimo",    "86"),
                ("entry_gaf_stop_loss",  "gaf_stop_loss_diario", "100.00"),
                ("entry_gaf_mercy",      "gaf_mercy_rule_lucro", "10.00"),
                ("entry_gaf_resgate",    "gaf_resgate_ativacao", "20.00"),
                ("entry_gaf_bloco",      "gaf_bloco_tamanho",    "5"),
                ("entry_gaf_divida_pct", "gaf_divida_recovery_pct", "30"),
            ]:
                _w = getattr(self, _attr, None)
                if _w:
                    _w.delete(0, "end")
                    _w.insert(0, cfg.get(_key, _def))

            if hasattr(self, "combo_gaf_perfil"):
                self.combo_gaf_perfil.set(cfg.get("gaf_perfil_risco", "Moderado"))
            if hasattr(self, "use_gaf_divida_recovery"):
                self.use_gaf_divida_recovery.set(bool(cfg.get("gaf_divida_recovery_enabled", True)))

            for _attr, _key, _def in [
                ("entry_salv_f1_boost",      "salvation_f1_boost_pct",    "50"),
                ("entry_salv_f1_ceiling",    "salvation_f1_ceiling",      "20.00"),
                ("entry_salv_f2_entry1_pct", "salvation_f2_entry1_pct",   "60"),
                ("entry_salv_f2_attempts",   "salvation_f2_max_attempts", "3"),
                ("entry_salv_f3_pct",        "salvation_f3_recovery_pct", "50"),
                ("entry_salv_f4_pct",        "salvation_f4_recovery_pct", "30"),
                ("entry_salv_f5_pct",        "salvation_f5_recovery_pct", "50"),
            ]:
                _w = getattr(self, _attr, None)
                if _w:
                    _w.delete(0, "end")
                    _w.insert(0, cfg.get(_key, _def))

            if hasattr(self, "salvation_instant_reentry"):
                self.salvation_instant_reentry.set(bool(cfg.get("salvation_instant_reentry", False)))

            def _fit2_set(attr, key, default):
                e = getattr(self, attr, None)
                if e:
                    e.delete(0, tk.END); e.insert(0, cfg.get(key, default))
            _fit2_set("entry_fit2_fast",     "fit2_ma_fast",    "1")
            _fit2_set("entry_fit2_slow",     "fit2_ma_slow",    "34")
            _fit2_set("entry_fit2_signal",   "fit2_signal",     "5")
            _fit2_set("entry_fit2_trend",    "fit2_trend",      "100")
            _fit2_set("entry_fit2_slope",    "fit2_slope_bars", "5")
            _fit2_set("entry_fit2_strength", "fit2_strength",   "0.30")

            # ── Protocolo Neural ───────────────────────────────────────────────
            def _neural_set(attr, key, default):
                e = getattr(self, attr, None)
                if e:
                    e.delete(0, tk.END); e.insert(0, cfg.get(key, default))
            _neural_set("entry_neural_window",    "neural_window_size",       "5")
            _neural_set("entry_neural_brake",     "neural_brake_min_stake",   "8.00")
            _neural_set("entry_neural_safe_drop", "neural_profit_safe_drop",  "15.00")
            for _i in range(6):
                _e = getattr(self, "_neural_stake_entries", {}).get(_i)
                if _e:
                    _e.delete(0, tk.END)
                    _e.insert(0, cfg.get(f"neural_stake_{_i}", ["2.00","2.00","4.00","8.00","16.00","4.00"][_i]))
            if hasattr(self, "var_neural_profit_safe"):
                self.var_neural_profit_safe.set(bool(cfg.get("neural_profit_safe", False)))
            if hasattr(self, "var_neural_bote_vote"):
                self.var_neural_bote_vote.set(bool(cfg.get("neural_bote_maximo_vote", True)))
        except Exception:
            pass
        except Exception:
            pass

        # SEAL: restaura campos numéricos, tipo MA e checkboxes
        try:
            def _seal_set(attr, key, default):
                e = getattr(self, attr, None)
                if e:
                    e.delete(0, tk.END); e.insert(0, cfg.get(key, default))
            _seal_set("entry_seal_fast",  "seal_ma_fast_period",  "5")
            _seal_set("entry_seal_slow",  "seal_ma_slow_period",  "8")
            _seal_set("entry_seal_trend", "seal_ma_trend_period", "100")
            _seal_set("entry_seal_sync",  "seal_sync_resolution", "300")
            _seal_set("entry_seal_filt",  "seal_filter_resolution", "300")
            _seal_set("entry_seal_sigp",  "seal_signal_period",   "5")
            avg_val = str(cfg.get("seal_ma_avg", "2"))
            if hasattr(self, "combo_seal_avg"):
                self.combo_seal_avg.set("EMA (2)" if avg_val == "2" else "SMA (1)")
            def _bool_val(key, default=False):
                v = cfg.get(key, default)
                if isinstance(v, bool): return v
                return str(v).upper() in ("S","SIM","Y","YES","TRUE","1")
            if hasattr(self, "seal_use_eng_ma"):  self.seal_use_eng_ma.set(_bool_val("seal_use_engulfing_ma_aligned"))
            if hasattr(self, "seal_use_macd_x"):  self.seal_use_macd_x.set(_bool_val("seal_use_macd_cross"))
            if hasattr(self, "seal_use_macd_z"):  self.seal_use_macd_z.set(_bool_val("seal_use_macd_zero"))
            if hasattr(self, "seal_use_hist_z"):  self.seal_use_hist_z.set(_bool_val("seal_use_histo_zero"))

            # ── HYDRA OTC V2 (FIX #2: persistência dos parâmetros editáveis) ──
            def _hv2_set(attr, key, default):
                e = getattr(self, attr, None)
                if e:
                    e.delete(0, tk.END); e.insert(0, str(cfg.get(key, default)))
            _hv2_set("entry_hv2_min_payout", "hydra_v2_min_payout",            "85")
            _hv2_set("entry_hv2_margin",     "hydra_v2_safety_margin",         "7")
            _hv2_set("entry_hv2_maxloss",    "hydra_v2_asset_max_loss_streak", "3")
            _hv2_set("entry_hv2_quar",       "hydra_v2_quarantine_min",        "20")
            _hv2_set("entry_hv2_minsigs",    "hydra_v2_min_signals_eval",      "10")
            _hv2_set("entry_hv2_minwr",      "hydra_v2_min_asset_wr_pct",      "0")
            _hv2_set("entry_hv2_maxscan",    "max_assets_per_scan",            "25")
            _hv2_set("entry_hv2_minnoscore", "hydra_v2_min_score_no_shadow",   "80")
            _hv2_set("entry_hv2_brain_max",     "hydra_v2_brain_max_risk",       "72")
            _hv2_set("entry_hv2_brain_caution", "hydra_v2_brain_caution_risk",   "55")
            _hv2_set("entry_hv2_brain_margin",  "hydra_v2_brain_caution_margin", "8")
            _hv2_set("entry_hv2_bt_candles", "hydra_v2_bt_candles", "100")
            _hv2_set("entry_hv2_bt_minwr",   "hydra_v2_bt_min_wr",  "60")
            _hv2_set("entry_hv2_bt_minops",  "hydra_v2_bt_min_ops", "3")
            _hv2_set("entry_hv2_bt_rebal_ops",  "hydra_v2_bt_rebalance_ops",   "10")
            _hv2_set("entry_hv2_bt_replace",    "hydra_v2_bt_replace_worst",   "3")
            _hv2_set("entry_hv2_bt_dyn_minops", "hydra_v2_bt_dynamic_min_ops", "2")
            _hv2_set("entry_hv2_guard_losses", "hydra_v2_global_loss_streak_pause", "3")
            _hv2_set("entry_hv2_guard_window", "hydra_v2_global_wr_window", "10")
            _hv2_set("entry_hv2_guard_wr",     "hydra_v2_global_min_wr", "45")
            _hv2_set("entry_hv2_guard_pause",  "hydra_v2_global_pause_min", "8")
            if hasattr(self, "combo_hv2_shadow_mode"):
                self.combo_hv2_shadow_mode.set(str(cfg.get("hydra_v2_shadow_mode", "confirmativo")))
            if hasattr(self, "var_hv2_block_lateral"):
                self.var_hv2_block_lateral.set(_bool_val("hydra_v2_block_lateral", True))
            if hasattr(self, "var_hv2_block_hostile"):
                self.var_hv2_block_hostile.set(_bool_val("hydra_v2_block_hostile", True))
            if hasattr(self, "var_hv2_use_shadow"):
                self.var_hv2_use_shadow.set(_bool_val("hydra_v2_use_shadow", True))
            if hasattr(self, "var_hv2_shadow_same_dir"):
                self.var_hv2_shadow_same_dir.set(_bool_val("hydra_v2_shadow_same_direction", True))
            if hasattr(self, "var_hv2_brain_enabled"):
                self.var_hv2_brain_enabled.set(_bool_val("hydra_v2_brain_enabled", True))
            if hasattr(self, "var_hv2_bt_limiter"):
                self.var_hv2_bt_limiter.set(_bool_val("hydra_v2_bt_limiter_enabled", False))
            if hasattr(self, "var_hv2_bt_dynamic"):
                self.var_hv2_bt_dynamic.set(_bool_val("hydra_v2_bt_dynamic_enabled", False))
            if hasattr(self, "var_hv2_global_guard"):
                self.var_hv2_global_guard.set(_bool_val("hydra_v2_global_guard_enabled", True))
            if hasattr(self, "var_hv2_ico_strict"):
                self.var_hv2_ico_strict.set(_bool_val("hydra_v2_ico_strict_personality", True))
            if hasattr(self, "var_hv2_vwlr_enabled"):
                self.var_hv2_vwlr_enabled.set(_bool_val("hydra_v2_vwlr_enabled", True))
        except Exception:
            pass

        try:
            self._on_strategy_change()  # mostra/esconde painel FIT/SEAL conforme estratégia salva
        except Exception:
            pass

    # =========================================================================
    # PIN DE SEGURANÇA
    # =========================================================================

    def show_pin_dialog(self, on_success, title="🔒 PIN", mode="verify"):
        c = self.colors
        win = tk.Toplevel(self.root)
        win.title(title)
        win.geometry("280x180")
        win.configure(bg=c["bg_card"])
        win.resizable(False, False)
        win.lift()
        win.focus_force()

        tk.Label(win, text=title, font=("Segoe UI", 12, "bold"),
                 bg=c["bg_card"], fg=c["primary"]).pack(pady=(14, 4))
        tk.Label(win, text="Digite o PIN:" if mode == "verify" else "Defina o PIN (min 4 dígitos):",
                 font=("Segoe UI", 9), bg=c["bg_card"], fg=c["text_muted"]).pack(pady=(0, 6))

        pin_var = tk.StringVar()
        entry_pin = ttk.Entry(win, textvariable=pin_var, show="●", width=10,
                              font=("Segoe UI", 14), justify="center")
        entry_pin.pack(pady=4)
        entry_pin.focus()

        msg_var = tk.StringVar()
        tk.Label(win, textvariable=msg_var, bg=c["bg_card"],
                 fg=c["danger"], font=("Segoe UI", 9)).pack(pady=2)

        def _confirm():
            pin = pin_var.get().strip()
            if mode == "set":
                if len(pin) < 4:
                    msg_var.set("PIN deve ter ao menos 4 dígitos.")
                    return
                self.app_pin.set(pin)
                self.use_pin_lock.set(True)
                win.destroy()
                on_success()
            else:
                if pin == self.app_pin.get():
                    win.destroy()
                    on_success()
                else:
                    msg_var.set("PIN incorreto.")
                    pin_var.set("")

        ttk.Button(win, text="✔  Confirmar", command=_confirm).pack(pady=(6, 4), ipadx=20)
        win.bind("<Return>", lambda e: _confirm())

    def lock_app(self):
        if not self.use_pin_lock.get() or not self.app_pin.get():
            self._append_log("⚠️ PIN não configurado. Ative nas configurações avançadas.", "WARN")
            return
        self.show_pin_dialog(
            on_success=lambda: self._append_log("🔓 Interface desbloqueada.", "SUCCESS"),
            title="🔐 Desbloqueio — Digite o PIN", mode="verify")

    # =========================================================================
    # AGENDADOR
    # =========================================================================

    def _on_window_minimize(self, event=None):
        """Chamado quando a janela é minimizada ou enviada para segundo plano.
        BUG-UI-5 FIX: debounce de 200ms — <Unmap> pode disparar múltiplas vezes
        consecutivas (widgets filhos, overlapping windows, troca de abas)."""
        if event and event.widget != self.root:
            return
        # Debounce: ignora se o último minimize foi há menos de 200ms
        _now = time.time()
        if _now - getattr(self, "_last_minimize_ts", 0.0) < 0.2:
            return
        self._last_minimize_ts = _now
        self._window_minimized = True

    def _on_window_restore(self, event=None):
        """Chamado quando a janela é restaurada/maximizada.
        BUG-UI-5 FIX: debounce de 200ms para evitar disparo múltiplo."""
        if event and event.widget != self.root:
            return
        if not self._window_minimized:
            return
        # Debounce: ignora disparos em cascata
        _now = time.time()
        if _now - getattr(self, "_last_restore_ts", 0.0) < 0.2:
            return
        self._last_restore_ts = _now
        self._window_minimized = False

        # Atualizações graduais ao restaurar — espaçadas para não sobrecarregar.
        # O poll de queue (100ms) já vai drenar msgs acumuladas sozinho.
        self.root.after(300,  self._do_dashboard_update)
        self.root.after(800,  self._flush_log_buffer)
        # Header: só agenda se o loop não está ativo (evita duplicata)
        if not getattr(self, "_header_timer_active", False):
            self.root.after(1500, self._update_header_info)
        # Pesados só se a aba respectiva estiver aberta
        self.root.after(2000, self._on_restore_heavy_update)

    def _on_restore_heavy_update(self):
        """Atualiza componentes pesados após restauração — só se aba visível."""
        try:
            if self._window_minimized:
                return  # minimizou de novo antes de completar
            nb  = self._info_tabs
            idx = nb.index(nb.select())
            if idx == 3:    # Gráfico & Stats
                self._graph_last_draw = 0
                self.update_graph()
            elif idx == 4:  # Inteligência
                self._intel_ranking_last = 0
                self._refresh_intel_ranking()
            elif idx == 5:  # Calibração IA
                self._ai_calib_last = 0
                self._refresh_ai_calibration()
        except Exception:
            pass

    def _go_background(self):
        """Oculta a janela principal e exibe o mini-indicador flutuante."""
        if not self.use_scheduler.get():
            messagebox.showwarning("Segundo Plano",
                "Ative o Agendador e defina um horário antes de ir para segundo plano.")
            return
        self.save_config()
        self._bg_active = True
        self.root.withdraw()          # some da tela E da barra de tarefas
        self._show_bg_indicator()

    def _show_bg_indicator(self):
        """Mini-badge flutuante no canto inferior direito.
        Mostra horário agendado + countdown + botão para restaurar."""
        try:
            if hasattr(self, "_bg_indicator") and self._bg_indicator.winfo_exists():
                return   # já aberto
        except Exception:
            pass

        c = self.colors
        ind = tk.Toplevel()
        ind.overrideredirect(True)          # sem borda
        ind.attributes("-topmost", True)    # sempre visível
        ind.attributes("-alpha", 0.92)
        ind.configure(bg=c["bg_card"])
        self._bg_indicator = ind

        # Calcula posição: canto inferior direito da tela
        sw = ind.winfo_screenwidth()
        sh = ind.winfo_screenheight()
        w, h = 260, 110
        ind.geometry(f"{w}x{h}+{sw - w - 12}+{sh - h - 48}")

        # Cabeçalho
        hdr = tk.Frame(ind, bg=c["primary"], pady=3)
        hdr.pack(fill="x")
        tk.Label(hdr, text="🤖 IQ Bot  —  Segundo Plano",
                 bg=c["primary"], fg="white",
                 font=("Segoe UI", 8, "bold")).pack(side="left", padx=8)

        # Conteúdo
        body = tk.Frame(ind, bg=c["bg_card"], pady=4)
        body.pack(fill="both", expand=True, padx=6)

        sched_str = self.scheduler_start_time.get()
        tk.Label(body, text=f"⏰ Agendado para: {sched_str}",
                 bg=c["bg_card"], fg=c["text_main"],
                 font=("Segoe UI", 9, "bold")).pack(anchor="w")

        self._bg_countdown_var = tk.StringVar(value="Calculando...")
        tk.Label(body, textvariable=self._bg_countdown_var,
                 bg=c["bg_card"], fg=c["primary"],
                 font=("Segoe UI", 8)).pack(anchor="w", pady=(2, 0))

        # Botão restaurar
        btn_frame = tk.Frame(ind, bg=c["bg_card"])
        btn_frame.pack(fill="x", padx=6, pady=(0, 4))
        tk.Button(btn_frame, text="↑ Restaurar Janela",
                  bg=c["bg_lighter"], fg=c["text_main"],
                  font=("Segoe UI", 8), relief="flat", cursor="hand2",
                  command=self._restore_from_background
                  ).pack(side="left", fill="x", expand=True)

        # Permite arrastar o indicador
        def _start_drag(e):
            ind._drag_x = e.x
            ind._drag_y = e.y
        def _do_drag(e):
            x = ind.winfo_x() + e.x - ind._drag_x
            y = ind.winfo_y() + e.y - ind._drag_y
            ind.geometry(f"+{x}+{y}")
        hdr.bind("<ButtonPress-1>",   _start_drag)
        hdr.bind("<B1-Motion>",       _do_drag)

        self._bg_update_countdown()

    def _bg_update_countdown(self):
        """Atualiza o countdown no mini-indicador a cada segundo."""
        try:
            if not hasattr(self, "_bg_indicator") or not self._bg_indicator.winfo_exists():
                return
            if not self._bg_active:
                return
            sched_str = self.scheduler_start_time.get().strip()
            now       = datetime.now()
            today_str = now.strftime("%Y-%m-%d")
            target    = datetime.strptime(f"{today_str} {sched_str}", "%Y-%m-%d %H:%M")
            if target < now:
                target = target.replace(day=target.day + 1)  # amanhã
            diff = int((target - now).total_seconds())
            if diff <= 0:
                self._bg_countdown_var.set("🚀 Iniciando agora...")
            else:
                h = diff // 3600
                m = (diff % 3600) // 60
                s = diff % 60
                self._bg_countdown_var.set(f"⏳ Faltam {h:02d}:{m:02d}:{s:02d}")
            self.root.after(1000, self._bg_update_countdown)
        except Exception:
            pass

    def _restore_from_background(self):
        """Restaura a janela principal do segundo plano."""
        self._bg_active = False
        try:
            if hasattr(self, "_bg_indicator") and self._bg_indicator.winfo_exists():
                self._bg_indicator.destroy()
        except Exception:
            pass
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def _scheduler_thread(self):
        scheduled_date = None
        while True:
            try:
                # BUG-UI-8 FIX: BooleanVar/StringVar.get() não é thread-safe no Tk.
                # Lê cópias Python planas que são atualizadas pelo mainthread,
                # evitando race condition em sessões longas.
                use_sched   = bool(getattr(self, "_sched_enabled_cache", False))
                start_str   = str(getattr(self, "_sched_time_cache", "09:00"))
                is_running  = bool(self.is_running)

                if not use_sched or is_running:
                    time.sleep(15)
                    continue
                now        = datetime.now()
                today_str  = now.strftime("%Y-%m-%d")
                target     = datetime.strptime(f"{today_str} {start_str}", "%Y-%m-%d %H:%M")
                diff       = (target - now).total_seconds()
                if -30 <= diff <= 30 and scheduled_date != today_str:
                    scheduled_date = today_str
                    self._append_log(f"⏰ Agendador: {start_str} — iniciando robô!", "SUCCESS")

                    # Se estava em segundo plano, restaura a janela primeiro
                    if getattr(self, "_bg_active", False):
                        self.root.after(0, self._restore_from_background)
                        time.sleep(0.5)  # pequena pausa para janela aparecer

                    if self.is_connected:
                        self.root.after(0, self.start_bot)
                    else:
                        self._append_log("⚠️ Agendador: não conectado. Cancela.", "ERROR")
            except Exception:
                pass
            time.sleep(15)

    # =========================================================================
    # MODO APRESENTAÇÃO (tela cheia)
    # =========================================================================

    def open_presentation_mode(self):
        c   = self.colors
        win = tk.Toplevel(self.root)
        win.title("🖥️ Modo Apresentação")
        win.configure(bg=c["bg_main"])
        win.attributes("-fullscreen", True)
        win.lift()
        win.focus_force()

        header = tk.Frame(win, bg=c["bg_card"], pady=14)
        header.pack(fill="x")
        tk.Label(header, text="🤖  ROBÔ IQ OPTION  —  MONITOR AO VIVO",
                 font=("Segoe UI", 22, "bold"),
                 bg=c["bg_card"], fg=c["primary"]).pack(side="left", padx=30)
        tk.Button(header, text="✕  Fechar (ESC)", bg=c["danger"], fg="white",
                  font=("Segoe UI", 12, "bold"), relief="flat", padx=14, pady=6,
                  cursor="hand2", command=win.destroy).pack(side="right", padx=20)
        win.bind("<Escape>", lambda e: win.destroy())

        cards_frame = tk.Frame(win, bg=c["bg_main"])
        cards_frame.pack(fill="x", padx=40, pady=30)
        for i in range(6): cards_frame.columnconfigure(i, weight=1)

        def _big_card(col, title, initial, size=46, color=None):
            color = color or c["text_main"]
            frame = tk.Frame(cards_frame, bg=c["bg_card"],
                             highlightbackground=c["border"], highlightthickness=1)
            frame.grid(row=0, column=col, sticky="nsew", padx=8, pady=4, ipadx=10, ipady=18)
            tk.Label(frame, text=title, font=("Segoe UI", 13),
                     bg=c["bg_card"], fg=c["text_muted"]).pack(pady=(14, 2))
            lbl = tk.Label(frame, text=initial, font=("Consolas", size, "bold"),
                           bg=c["bg_card"], fg=color)
            lbl.pack(pady=(0, 14))
            return lbl

        p_balance  = _big_card(0, "💰 Saldo",        "$0.00",    color=c["text_main"])
        p_profit   = _big_card(1, "📈 Lucro",        "$0.00",    color=c["success"])
        p_score    = _big_card(2, "🏆 Placar",       "0 × 0",    color=c["primary"])
        p_assert   = _big_card(3, "🎯 Assertividade","0.0%",     color=c["secondary"])
        p_timer    = _big_card(4, "⏱️ Tempo",         "00:00:00", color="white", size=38)
        p_gale     = _big_card(5, "⚡ Max Gale",      "0",        color=c["warning"])

        streak_frame = tk.Frame(win, bg=c["bg_card"],
                                highlightbackground=c["border"], highlightthickness=1)
        streak_frame.pack(fill="x", padx=40, pady=(16, 0), ipady=10)
        tk.Label(streak_frame, text="Sequência:", font=("Segoe UI", 14),
                 bg=c["bg_card"], fg=c["text_muted"]).pack(side="left", padx=20)
        p_streak_canvas = tk.Canvas(streak_frame, bg=c["bg_card"],
                                     height=32, width=360, highlightthickness=0)
        p_streak_canvas.pack(side="left", padx=10, pady=4)

        def _draw_pres_streak():
            p_streak_canvas.delete("all")
            if not self._streak_history:
                p_streak_canvas.create_text(10, 16, anchor="w", text="— sem operações —",
                                            fill=c["text_muted"], font=("Segoe UI", 12))
                return
            r, gap, x = 13, 7, 16
            for result in self._streak_history:
                color  = c["success"] if result == "W" else c["danger"]
                border = "#00b050"   if result == "W" else "#c62828"
                p_streak_canvas.create_oval(x-r, 16-r, x+r, 16+r,
                                             fill=color, outline=border, width=2)
                lbl = "W" if result == "W" else "L"
                p_streak_canvas.create_text(x, 16, text=lbl,
                                             fill="white", font=("Consolas", 9, "bold"))
                x += (r * 2) + gap
            p_streak_canvas.config(width=max(360, x + 10))

        p_last = tk.Label(win, text="Aguardando operação...", font=("Segoe UI", 16),
                           bg=c["bg_main"], fg=c["text_muted"])
        p_last.pack(fill="x", padx=40, pady=20, anchor="w")

        def _update_pres():
            if not win.winfo_exists(): return
            try:
                bal = "$ ****" if self.privacy_mode else f"${self.current_balance:.2f}"
                prf = "$ ****" if self.privacy_mode else f"${self.profit_session:.2f}"
                pcolor = c["success"] if self.profit_session >= 0 else c["danger"]
                p_balance.config(text=bal)
                p_profit.config(text=prf, fg=pcolor)
                total = self.win_count + self.loss_count
                assertivity = (self.win_count / total * 100) if total > 0 else 0.0
                p_score.config(text=f"{self.win_count}  ×  {self.loss_count}")
                p_assert.config(text=f"{assertivity:.1f}%")
                p_gale.config(text=str(self.max_gale_val))
                if self.is_running and self.start_time:
                    delta = datetime.now() - self.start_time
                    p_timer.config(text=str(delta).split('.')[0])
                if self._streak_history:
                    _draw_pres_streak()
                if self.session_trades:
                    last = self.session_trades[-1]
                    res  = last.get("result", "")
                    rc   = c["success"] if res == "WIN" else c["danger"]
                    lucro = last.get("lucro", "")
                    if self.privacy_mode: lucro = "****"
                    p_last.config(
                        text=f"Último: {last.get('hora','')}  │  "
                             f"{last.get('ativo','')} {last.get('dir','').upper()}  │  "
                             f"{res}  {lucro}  │  {last.get('info','')}",
                        fg=rc)
            except Exception:
                pass
            win.after(1000, _update_pres)

        _draw_pres_streak()
        _update_pres()

    # =========================================================================
    # RESUMO DE SESSÃO (popup pós-stop)
    # =========================================================================

    def show_session_summary(self):
        if not self.session_trades and self.profit_session == 0:
            return
        c    = self.colors
        bg   = c["bg_card"]
        bg_a = c["bg_lighter"]
        ok   = c["success"]
        err  = c["danger"]
        pri  = c["primary"]
        sec  = c["secondary"]
        txt  = c["text_main"]
        mut  = c["text_muted"]
        warn = c["warning"]

        win = tk.Toplevel(self.root)
        win.title("📊 Relatório de Sessão")
        win.configure(bg=bg)
        win.resizable(True, True)
        win.lift()
        win.focus_force()

        total       = self.win_count + self.loss_count
        assertivity = (self.win_count / total * 100) if total > 0 else 0
        duration    = (datetime.now() - self.start_time
                       if self.start_time else timedelta(0))
        res_color   = ok if self.profit_session >= 0 else err
        cfg         = getattr(self, "_session_config", {})

        # ── Mini gráfico inline ──────────────────────────────────────────────
        if HAS_MATPLOTLIB and len(self.balance_history) >= 2:
            try:
                cf = tk.Frame(win, bg=bg)
                cf.pack(fill="x", padx=10, pady=(10, 0))
                fig_i = Figure(figsize=(5.0, 1.9), dpi=88)
                fig_i.patch.set_facecolor("#1a1a2e")
                ax = fig_i.add_subplot(111)
                ax.set_facecolor("#1a1a2e")
                y_vals = [x[1] for x in self.balance_history]
                clr    = "#00e676" if self.profit_session >= 0 else "#ff5252"
                ax.fill_between(range(len(y_vals)), y_vals, 0,
                                where=[v >= 0 for v in y_vals],
                                alpha=0.22, color="#00e676", interpolate=True)
                ax.fill_between(range(len(y_vals)), y_vals, 0,
                                where=[v < 0  for v in y_vals],
                                alpha=0.22, color="#ff5252", interpolate=True)
                ax.plot(range(len(y_vals)), y_vals, color=clr,
                        linewidth=2.0, marker="o", markersize=3.5)
                ax.axhline(y=0, color="#555", linestyle="--", linewidth=0.8)
                ax.set_title("Evolução P&L ($)", color="#aaa", fontsize=8)
                ax.tick_params(colors="#888", labelsize=7)
                for sp in ax.spines.values():
                    sp.set_edgecolor("#333")
                ax.grid(True, linestyle=":", alpha=0.3, color="#555")
                fig_i.tight_layout(pad=0.4)
                ic = FigureCanvasTkAgg(fig_i, master=cf)
                ic.draw()
                ic.get_tk_widget().pack(fill="x")
            except Exception:
                pass

        # ── Cabeçalho ────────────────────────────────────────────────────────
        tk.Label(win, text="📊 RELATÓRIO DE SESSÃO",
                 font=("Segoe UI", 14, "bold"), bg=bg, fg=pri).pack(pady=(10, 2))
        sign = "+" if self.profit_session >= 0 else ""
        tk.Label(win, text=f"Lucro Final: {sign}${self.profit_session:.2f}",
                 font=("Segoe UI", 20, "bold"), bg=bg, fg=res_color).pack(pady=(0, 4))

        # ── Notebook de seções ────────────────────────────────────────────────
        nb_sum = ttk.Notebook(win)
        nb_sum.pack(fill="both", expand=True, padx=10, pady=4)

        def _tab(label):
            f = tk.Frame(nb_sum, bg=bg_a, padx=14, pady=10)
            nb_sum.add(f, text=f" {label} ")
            return f

        def _row(parent, label, value, val_color=None, sep=False):
            if sep:
                ttk.Separator(parent, orient="horizontal").pack(fill="x", pady=5)
            r = tk.Frame(parent, bg=bg_a)
            r.pack(fill="x", pady=2)
            tk.Label(r, text=label, font=("Segoe UI", 9),
                     bg=bg_a, fg=mut, anchor="w").pack(side="left")
            tk.Label(r, text=value, font=("Segoe UI", 9, "bold"),
                     bg=bg_a, fg=val_color or txt, anchor="e").pack(side="right")

        # ── Aba 1: Resultados ─────────────────────────────────────────────────
        tab_res = _tab("📈 Resultados")
        _row(tab_res, "Placar:",
             f"{self.win_count}W  ×  {self.loss_count}L",
             ok if self.win_count >= self.loss_count else err)
        _row(tab_res, "Assertividade:", f"{assertivity:.1f}%",
             ok if assertivity >= 60 else (err if assertivity < 50 else warn))
        _row(tab_res, "Total de Operações:", str(total))
        _row(tab_res, "Max Gale Atingido:", str(self.max_gale_val))
        _row(tab_res, "Duração:", str(duration).split(".")[0], sep=True)
        _row(tab_res, "Início:",
             self.start_time.strftime("%H:%M:%S") if self.start_time else "—")
        _row(tab_res, "Término:", datetime.now().strftime("%H:%M:%S"))

        # Métricas extras
        profits = []
        for t in self.session_trades:
            raw = t.get("lucro", "")
            try:
                profits.append(float(str(raw).replace("+", "").replace("$", "")))
            except Exception:
                pass
        if profits:
            best = max(profits)
            worst = min(profits)
            peak = dd = cum = 0.0
            for p in profits:
                cum += p
                if cum > peak: peak = cum
                if (peak - cum) > dd: dd = peak - cum
            roi = (self.profit_session / self.initial_balance_session * 100
                   if self.initial_balance_session > 0 else 0.0)
            _row(tab_res, "Melhor Trade:",  f"+${best:.2f}",       ok,  sep=True)
            _row(tab_res, "Pior Trade:",    f"-${abs(worst):.2f}", err)
            _row(tab_res, "Drawdown Máx.:", f"-${dd:.2f}",         warn)
            _row(tab_res, "ROI da Sessão:", f"{roi:+.2f}%",
                 ok if roi >= 0 else err)

        # ── Aba 2: Configuração ───────────────────────────────────────────────
        tab_cfg = _tab("⚙️ Configuração")

        strat_name = ("🤖 IA Catalogador"
                       if cfg.get("use_cataloger")
                       else cfg.get("strategy", "N/A"))
        _row(tab_cfg, "Estratégia:",    strat_name,              sec)
        _row(tab_cfg, "Timeframe:",     cfg.get("timeframe",     "—"))
        _row(tab_cfg, "Mercado:",       cfg.get("market_type",   "—"))
        _row(tab_cfg, "Corretora:",     cfg.get("broker",        "IQ Option"))
        _row(tab_cfg, "Conta:",         cfg.get("account_type",  "—"))
        _row(tab_cfg, "Valor Base:",   f"${cfg.get('amount','—')}",   sep=True)
        _row(tab_cfg, "Stop Win:",     f"${cfg.get('stop_win','—')}",  ok)
        _row(tab_cfg, "Stop Loss:",    f"${cfg.get('stop_loss','—')}",  err)

        mgmt = cfg.get("management", "—")
        _row(tab_cfg, "Gerenciamento:", mgmt, sec, sep=True)
        if mgmt in ("Martingale", "Martingale Próximo Sinal"):
            _row(tab_cfg, "  Fator:",   str(cfg.get("martingale_factor", "—")))
            _row(tab_cfg, "  Níveis:",  str(cfg.get("martingale_levels", "—")))
            if cfg.get("use_mart_recovery"):
                _row(tab_cfg, "  🔄 Recuperação:", f"Lucro até G{cfg.get('mart_recovery_from_gale','—')} | G(N+1)+ recupera")
        elif mgmt == "4x2":
            _row(tab_cfg, "  Limite Wins:",   str(cfg.get("fx2_limit_wins",   "4")))
            _row(tab_cfg, "  Limite Losses:", str(cfg.get("fx2_limit_losses", "2")))
        elif mgmt == "Soros":
            _row(tab_cfg, "  Níveis Soros:", str(cfg.get("soros_levels", "—")))
        elif mgmt in ("Masaniello", "Masaniello 2.0"):
            _row(tab_cfg, "  Alvo Wins:", str(cfg.get("masaniello_wins",  "—")))
            _row(tab_cfg, "  Total Ops:", str(cfg.get("masaniello_total", "—")))
            _row(tab_cfg, "  Proteção:",      cfg.get("masaniello_protection", "—"))
            if mgmt == "Masaniello 2.0":
                _row(tab_cfg, "  Modo:", "Ciclo Vivo (stake por qualidade + teto de risco)")

        elif mgmt == "HYDRA Predador":
            _row(tab_cfg, "  🐍 Batedor (valor):",   f"R${cfg.get('hp_batedor_amount','—')}")
            _row(tab_cfg, "  🦖 Predador (valor):",  f"R${cfg.get('hp_predador_amount','—')}")
            _row(tab_cfg, "  Score mín. Batedor:",   str(cfg.get("hp_min_score_batedor","3.0")))
            _row(tab_cfg, "  Score mín. Predador:",  str(cfg.get("hp_min_score_predador","5.0")))
            _row(tab_cfg, "  Regime TREND p/ Pred:", "SIM" if cfg.get("hp_require_trend", True) else "NÃO")
            _row(tab_cfg, "  Soros máx (×Predador):", str(cfg.get("hp_max_soros_mult","3.0")))
            _row(tab_cfg, "  Recuperação dívida:",   "ATIVA — Soros inflado automaticamente")

        confs = cfg.get("confluences_list", [])
        _row(tab_cfg, "Confluências:",
             ", ".join(confs) if confs else "Nenhuma", sec, sep=True)

        filters_on = []
        if cfg.get("use_quality_filter"):
            _qf_tags = []
            if cfg.get("qf_block_synthetic",        True): _qf_tags.append("Sint.")
            if cfg.get("qf_block_exotic_fx",        True): _qf_tags.append("FX-Exót.")
            if cfg.get("qf_block_meme_crypto",      True): _qf_tags.append("Meme")
            if cfg.get("qf_block_us_stocks_hours",  True): _qf_tags.append("NYSE-hrs")
            filters_on.append(f"Qualidade({'|'.join(_qf_tags) or 'off'})")
        if cfg.get("use_trend_filter"):     filters_on.append("Tendência")
        if cfg.get("use_strong_trend_filter"): filters_on.append("Tendencia Forte")
        if cfg.get("use_doji_filter"):      filters_on.append("Anti-Doji")
        if cfg.get("use_pre_backtest"):     filters_on.append("Pre-Backtest")
        if cfg.get("use_news_filter"):      filters_on.append("TTZ/Notícias")
        if cfg.get("use_multi_timeframe"):  filters_on.append("Multi-Timeframe")
        if cfg.get("use_living_brain"):     filters_on.append("IA Viva OTC")
        if cfg.get("use_realtime_payout"):
            filters_on.append(f"Payout≥{cfg.get('min_payout','—')}%")
        _row(tab_cfg, "Filtros Ativos:",
             ", ".join(filters_on) if filters_on else "Nenhum", warn)

        # ── Aba 3: Histórico ──────────────────────────────────────────────────
        tab_hist = _tab("📋 Histórico")
        hist_cols = ("hora", "ativo", "dir", "resultado", "lucro")
        tree_h = ttk.Treeview(tab_hist, columns=hist_cols,
                               show="headings", height=12)
        for col, hdr, w in [
            ("hora",      "Hora",   70),
            ("ativo",     "Ativo",  90),
            ("dir",       "Ordem",  65),
            ("resultado", "Status", 75),
            ("lucro",     "Lucro",  80),
        ]:
            tree_h.heading(col, text=hdr)
            tree_h.column(col, width=w, anchor="center")
        sc_h = ttk.Scrollbar(tab_hist, orient="vertical",
                              command=tree_h.yview)
        tree_h.configure(yscroll=sc_h.set)
        tree_h.pack(side="left", fill="both", expand=True)
        sc_h.pack(side="right", fill="y")
        tree_h.tag_configure("win",    background="#1b5e20", foreground="white")
        tree_h.tag_configure("loss",   background="#b71c1c", foreground="white")
        tree_h.tag_configure("empate", background="#1a3020", foreground="#ffcc44")  # FIX BUG-UI-C
        for t in self.session_trades:
            _r = t.get("result", "")
            tag = "win" if _r == "WIN" else ("empate" if _r == "EMPATE" else "loss")
            tree_h.insert("", tk.END,
                           values=(t.get("hora",""), t.get("ativo",""),
                                   t.get("dir",""),  t.get("result",""),
                                   t.get("lucro","")),
                           tags=(tag,))

        # ── Botões ────────────────────────────────────────────────────────────
        btn_frame = tk.Frame(win, bg=bg)
        btn_frame.pack(pady=8, fill="x", padx=14)

        def _export_txt():
            path = filedialog.asksaveasfilename(
                defaultextension=".txt",
                filetypes=[("Texto", "*.txt")],
                initialfile=f"sessao_{datetime.now().strftime('%Y%m%d_%H%M')}.txt")
            if not path:
                return
            try:
                lines = []
                lines.append("=" * 52)
                lines.append("    RELATÓRIO DE SESSÃO — ROBÔ IQ OPTION v8")
                lines.append("=" * 52)
                lines.append(f"Data/Hora:       {datetime.now().strftime('%d/%m/%Y %H:%M')}")
                lines.append(f"Conta:           {cfg.get('account_type','—')}")
                lines.append(f"Duração:         {str(duration).split('.')[0]}")
                lines.append("-" * 52)
                lines.append("RESULTADO")
                lines.append(f"  Lucro Final:   ${self.profit_session:+.2f}")
                lines.append(f"  Placar:        {self.win_count}W / {self.loss_count}L")
                lines.append(f"  Assertividade: {assertivity:.1f}%")
                lines.append(f"  Max Gale:      {self.max_gale_val}")
                if profits:
                    lines.append(f"  Melhor Trade:  +${best:.2f}")
                    lines.append(f"  Pior Trade:    -${abs(worst):.2f}")
                    lines.append(f"  Drawdown Máx:  -${dd:.2f}")
                    lines.append(f"  ROI:           {roi:+.2f}%")
                lines.append("-" * 52)
                lines.append("CONFIGURAÇÃO")
                lines.append(f"  Estratégia:    {strat_name}")
                lines.append(f"  Timeframe:     {cfg.get('timeframe','—')}")
                lines.append(f"  Mercado:       {cfg.get('market_type','—')}")
                lines.append(f"  Valor Base:    ${cfg.get('amount','—')}")
                lines.append(f"  Stop Win:      ${cfg.get('stop_win','—')}")
                lines.append(f"  Stop Loss:     ${cfg.get('stop_loss','—')}")
                lines.append(f"  Gerenciamento: {mgmt}")
                lines.append(f"  Confluências:  {', '.join(confs) if confs else 'Nenhuma'}")
                lines.append(f"  Filtros:       {', '.join(filters_on) if filters_on else 'Nenhum'}")
                lines.append("-" * 52)
                lines.append("HISTÓRICO DE OPERAÇÕES")
                for t in self.session_trades:
                    lines.append(
                        f"[{t.get('hora','')}] {t.get('ativo','')} {t.get('dir','')} "
                        f"| {t.get('result','')} {t.get('lucro','')} "
                        f"| {t.get('info','')}")
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                messagebox.showinfo("✅", f"Relatório salvo!\n{path}")
            except Exception as e:
                messagebox.showerror("Erro", str(e))

        def _export_png():
            """Gera uma imagem PNG do relatório completo usando matplotlib."""
            if not HAS_MATPLOTLIB:
                messagebox.showwarning("Aviso", "matplotlib não instalado.\npip install matplotlib")
                return
            path = filedialog.asksaveasfilename(
                defaultextension=".png",
                filetypes=[("Imagem PNG", "*.png")],
                initialfile=f"sessao_{datetime.now().strftime('%Y%m%d_%H%M')}.png")
            if not path:
                return
            try:
                import matplotlib
                matplotlib.use("Agg")
                import matplotlib.pyplot as plt
                import matplotlib.gridspec as gridspec

                # Dados para o PNG
                profit_color = "#00e676" if self.profit_session >= 0 else "#ff5252"
                sign         = "+" if self.profit_session >= 0 else ""
                asser_color  = "#00e676" if assertivity >= 60 else ("#ffab00" if assertivity >= 50 else "#ff5252")

                fig = plt.figure(figsize=(10, 12), facecolor="#1a1a2e")
                gs  = gridspec.GridSpec(4, 2, figure=fig,
                                        hspace=0.55, wspace=0.4,
                                        top=0.93, bottom=0.05,
                                        left=0.08, right=0.96)

                # ── Header ──────────────────────────────────────────────────
                fig.text(0.5, 0.97, "ROBÔ IQ OPTION v8 — Relatório de Sessão",
                         ha="center", va="top",
                         fontsize=16, fontweight="bold", color="#7c4dff",
                         fontfamily="monospace")
                fig.text(0.5, 0.94,
                         f"{datetime.now().strftime('%d/%m/%Y %H:%M')}  |  "
                         f"Duração: {str(duration).split('.')[0]}  |  "
                         f"Conta: {cfg.get('account_type','—')}",
                         ha="center", va="top", fontsize=9, color="#888899")

                def _stat_ax(ax, title, value, val_color, sub=None):
                    """Painel de estatística único."""
                    ax.set_facecolor("#16162a")
                    ax.set_xticks([]); ax.set_yticks([])
                    for sp in ax.spines.values(): sp.set_edgecolor("#333355")
                    ax.text(0.5, 0.65, value, ha="center", va="center",
                            fontsize=18, fontweight="bold", color=val_color,
                            transform=ax.transAxes)
                    ax.text(0.5, 0.22, title, ha="center", va="center",
                            fontsize=8, color="#aaaacc", transform=ax.transAxes)
                    if sub:
                        ax.text(0.5, 0.06, sub, ha="center", va="center",
                                fontsize=7, color="#666688", transform=ax.transAxes)

                # ── Linha 1: 4 cards de stats ───────────────────────────────
                ax_profit = fig.add_subplot(gs[0, 0])
                ax_score  = fig.add_subplot(gs[0, 1])
                _stat_ax(ax_profit, "Lucro Final",
                         f"{sign}${self.profit_session:.2f}", profit_color,
                         f"ROI {roi:+.1f}%" if profits else None)
                _stat_ax(ax_score, "Placar & Assertividade",
                         f"{self.win_count}W / {self.loss_count}L",
                         "#00e676" if self.win_count >= self.loss_count else "#ff5252",
                         f"{assertivity:.1f}% assertividade")

                # ── Linha 2: gráfico P&L ─────────────────────────────────
                ax_chart = fig.add_subplot(gs[1, :])
                ax_chart.set_facecolor("#12122a")
                ax_chart.set_title("Evolução do Lucro ($)", color="#aaaacc",
                                   fontsize=9, pad=6)
                if len(self.balance_history) >= 2:
                    y_vals = [x[1] for x in self.balance_history]
                    xs     = list(range(len(y_vals)))
                    ax_chart.fill_between(xs, y_vals, 0,
                                          where=[v >= 0 for v in y_vals],
                                          alpha=0.25, color="#00e676", interpolate=True)
                    ax_chart.fill_between(xs, y_vals, 0,
                                          where=[v <  0 for v in y_vals],
                                          alpha=0.25, color="#ff5252", interpolate=True)
                    ax_chart.plot(xs, y_vals, color=profit_color,
                                  linewidth=2.0, marker="o", markersize=3.5)
                    ax_chart.axhline(y=0, color="#555577", linestyle="--", linewidth=0.8)
                ax_chart.tick_params(colors="#888899", labelsize=7)
                for sp in ax_chart.spines.values(): sp.set_edgecolor("#333355")
                ax_chart.grid(True, linestyle=":", alpha=0.25, color="#444466")

                # ── Linha 3: métricas + configuração ─────────────────────────
                ax_cfg  = fig.add_subplot(gs[2, :])
                ax_cfg.axis("off")
                ax_cfg.set_facecolor("#16162a")
                cfg_lines = [
                    f"Estratégia: {strat_name}   |   Timeframe: {cfg.get('timeframe','—')}   |   Gerenciamento: {mgmt}",
                    f"Confluências: {', '.join(confs) if confs else 'Nenhuma'}",
                    f"Filtros: {', '.join(filters_on) if filters_on else 'Nenhum'}   |   "
                    f"Melhor: +${best:.2f}   |   Pior: -${abs(worst):.2f}   |   Drawdown: -${dd:.2f}" if profits else "",
                ]
                for i, line in enumerate(cfg_lines):
                    if line:
                        ax_cfg.text(0.01, 0.85 - i * 0.32, line,
                                    transform=ax_cfg.transAxes,
                                    fontsize=8, color="#aaaacc",
                                    fontfamily="monospace",
                                    verticalalignment="top")

                # ── Linha 4: histórico de trades ─────────────────────────────
                ax_hist = fig.add_subplot(gs[3, :])
                ax_hist.axis("off")
                ax_hist.set_facecolor("#12122a")
                if self.session_trades:
                    col_labels = ["Hora", "Ativo", "Dir", "Resultado", "Lucro"]
                    rows = [(t.get("hora",""), t.get("ativo",""), t.get("dir",""),
                             t.get("result",""), t.get("lucro",""))
                            for t in self.session_trades[-20:]]  # max 20 trades na imagem
                    tbl = ax_hist.table(cellText=rows, colLabels=col_labels,
                                        loc="center", cellLoc="center")
                    tbl.auto_set_font_size(False)
                    tbl.set_fontsize(7)
                    for (row, col), cell in tbl.get_celld().items():
                        cell.set_facecolor("#1e1e32" if row % 2 == 0 else "#16162a")
                        cell.set_edgecolor("#333355")
                        cell.set_text_props(color="#ccccee")
                        if row == 0:
                            cell.set_facecolor("#7c4dff")
                            cell.set_text_props(color="white", fontweight="bold")
                    ax_hist.set_title(f"Últimas {len(rows)} Operações",
                                      color="#aaaacc", fontsize=8, pad=4)

                fig.savefig(path, dpi=120, bbox_inches="tight",
                            facecolor="#1a1a2e", edgecolor="none")
                plt.close(fig)
                messagebox.showinfo("✅", f"Imagem exportada!\n{path}")
            except Exception as e:
                messagebox.showerror("Erro ao exportar PNG", str(e))

        tk.Button(btn_frame, text="📄  SALVAR TXT", command=_export_txt,
                  bg=pri, fg="white", relief="flat", cursor="hand2",
                  font=("Segoe UI", 10, "bold"), padx=10, pady=6
                  ).pack(side="left", fill="x", expand=True, padx=(0, 3))
        tk.Button(btn_frame, text="🖼️  EXPORTAR PNG", command=_export_png,
                  bg="#1565c0", fg="white", relief="flat", cursor="hand2",
                  font=("Segoe UI", 10, "bold"), padx=10, pady=6
                  ).pack(side="left", fill="x", expand=True, padx=3)
        tk.Button(btn_frame, text="✕  Fechar", command=win.destroy,
                  bg=bg, fg=mut, relief="flat", cursor="hand2",
                  font=("Segoe UI", 9), padx=10, pady=6
                  ).pack(side="left", fill="x", expand=True, padx=(3, 0))

        win.update_idletasks()
        win.geometry("680x820")
        rx = self.root.winfo_x() + self.root.winfo_width()  // 2 - 340
        ry = self.root.winfo_y() + self.root.winfo_height() // 2 - 410
        # garante que a janela não saia da tela
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        rx = max(0, min(rx, screen_w - 680))
        ry = max(0, min(ry, screen_h - 820))
        win.geometry(f"680x820+{rx}+{ry}")


    # =========================================================================
    # HEATMAP DE PERFORMANCE — Hora×Ativo e Ranking por Estratégia
    # =========================================================================
    # Usa os trades já persistidos em self.trades_db (trades_history.json).
    # Cada trade tem "hora" (HH:MM:SS), "ativo", "result" e, a partir desta
    # versão, "strategy" e "raw_profit" (ver FIX HEATMAP-STRATEGY no engine).
    # Trades antigos gravados antes desse fix não têm "strategy" — entram
    # agrupados em "Não classificado" em vez de quebrar o gráfico.

    def _collect_all_persisted_trades(self):
        """Achata self.trades_db (dict por dia) numa lista única de trades."""
        out = []
        for day_entry in self.trades_db.values():
            out.extend(day_entry.get("trades", []))
        return out

    def _build_performance_heatmap_tab(self, parent, c):
        if not HAS_MATPLOTLIB:
            tk.Label(parent, text="Instale matplotlib para ver o heatmap:\npip install matplotlib",
                     bg=c["bg_card"], fg=c["text_muted"], font=("Segoe UI", 10),
                     justify="center").pack(expand=True)
            return

        wrap = tk.Frame(parent, bg=c["bg_card"])
        wrap.pack(fill="both", expand=True)

        # ── Sub-notebook: Hora × Ativo | Ranking de Estratégias ─────────────
        sub_nb = ttk.Notebook(wrap)
        sub_nb.pack(fill="both", expand=True, padx=6, pady=6)
        tab_ha = tk.Frame(sub_nb, bg=c["bg_card"])
        sub_nb.add(tab_ha, text=" ⏰ Hora × Ativo ")
        tab_st = tk.Frame(sub_nb, bg=c["bg_card"])
        sub_nb.add(tab_st, text=" 🧠 Por Estratégia ")

        fig_ha = Figure(facecolor=c["bg_card"], figsize=(9, 5.5))
        ax_ha = fig_ha.add_subplot(111)
        canv_ha = FigureCanvasTkAgg(fig_ha, master=tab_ha)
        canv_ha.get_tk_widget().pack(fill="both", expand=True)

        fig_st = Figure(facecolor=c["bg_card"], figsize=(9, 5.5))
        ax_st = fig_st.add_subplot(111)
        canv_st = FigureCanvasTkAgg(fig_st, master=tab_st)
        canv_st.get_tk_widget().pack(fill="both", expand=True)

        min_ops_var = tk.IntVar(value=3)
        ctrl = tk.Frame(wrap, bg=c["bg_card"])
        ctrl.pack(fill="x", padx=10, pady=(0, 4))
        tk.Label(ctrl, text="Mín. operações por célula/estratégia:",
                 font=("Segoe UI", 8), bg=c["bg_card"], fg=c["text_muted"]).pack(side="left")
        spin = tk.Spinbox(ctrl, from_=1, to=50, width=4, textvariable=min_ops_var)
        spin.pack(side="left", padx=6)

        def _hour_of(hora_str):
            try:
                return int(str(hora_str).split(":")[0])
            except (ValueError, IndexError):
                return None

        def _redraw(*_):
            trades = self._collect_all_persisted_trades()
            min_ops = max(1, min_ops_var.get())

            # ── Gráfico 1: Win rate por Hora × Ativo ─────────────────────────
            ax_ha.clear()
            ax_ha.set_facecolor(c["bg_lighter"])
            cells = {}  # (hour, asset) -> [wins, total]
            assets_seen = {}
            for t in trades:
                if t.get("result") not in ("WIN", "LOSS"):
                    continue
                h = _hour_of(t.get("hora", ""))
                a = t.get("ativo") or "?"
                if h is None:
                    continue
                assets_seen[a] = assets_seen.get(a, 0) + 1
                key = (h, a)
                w, tot = cells.get(key, [0, 0])
                if t.get("result") == "WIN":
                    w += 1
                tot += 1
                cells[key] = [w, tot]

            top_assets = [a for a, _ in sorted(assets_seen.items(),
                                                 key=lambda kv: kv[1], reverse=True)[:10]]
            if not top_assets:
                ax_ha.text(0.5, 0.5, "Sem dados suficientes ainda\n(opere por alguns dias para o heatmap aparecer)",
                           transform=ax_ha.transAxes, ha="center", va="center",
                           color=c["text_muted"], fontsize=10)
            else:
                hours = list(range(24))
                grid = []
                for a in top_assets:
                    row = []
                    for h in hours:
                        w, tot = cells.get((h, a), [0, 0])
                        row.append((w / tot * 100.0) if tot >= min_ops else float("nan"))
                    grid.append(row)
                arr = np.array(grid, dtype=float)
                masked = np.ma.masked_invalid(arr)
                cmap = plt.get_cmap("RdYlGn")
                try:
                    cmap = cmap.copy()  # evita mutar o colormap global (mpl >= 3.4)
                except AttributeError:
                    pass
                cmap.set_bad(color=c["bg_lighter"])
                im = ax_ha.imshow(masked, cmap=cmap, vmin=30, vmax=80, aspect="auto")
                ax_ha.set_xticks(range(24))
                ax_ha.set_xticklabels([f"{h:02d}h" for h in hours], fontsize=6.5,
                                       color=c["text_muted"], rotation=90)
                ax_ha.set_yticks(range(len(top_assets)))
                ax_ha.set_yticklabels(top_assets, fontsize=7.5, color=c["text_muted"])
                for i, a in enumerate(top_assets):
                    for j, h in enumerate(hours):
                        w, tot = cells.get((h, a), [0, 0])
                        if tot >= min_ops:
                            ax_ha.text(j, i, f"{w}/{tot}", ha="center", va="center",
                                       fontsize=5.2, color="black")
                ax_ha.set_title("Win Rate (%) por Hora × Ativo — histórico completo",
                                color=c["text_main"], fontsize=10, fontweight="bold")
                for sp in ax_ha.spines.values():
                    sp.set_edgecolor(c["border"])
                try:
                    fig_ha.colorbar(im, ax=ax_ha, fraction=0.025, pad=0.01)
                except Exception:
                    pass
            fig_ha.tight_layout()
            canv_ha.draw_idle()

            # ── Gráfico 2: Ranking por Estratégia ────────────────────────────
            ax_st.clear()
            ax_st.set_facecolor(c["bg_lighter"])
            strat_stats = {}  # nome -> [wins, total, pnl]
            for t in trades:
                if t.get("result") not in ("WIN", "LOSS"):
                    continue
                name = t.get("strategy") or "Não classificado"
                w, tot, pnl = strat_stats.get(name, [0, 0, 0.0])
                tot += 1
                if t.get("result") == "WIN":
                    w += 1
                rp = t.get("raw_profit")
                if isinstance(rp, (int, float)):
                    pnl += rp
                strat_stats[name] = [w, tot, pnl]

            rows = [(name, w, tot, pnl) for name, (w, tot, pnl) in strat_stats.items()
                    if tot >= min_ops]
            rows.sort(key=lambda r: (r[1] / r[2]), reverse=True)

            if not rows:
                ax_st.text(0.5, 0.5, "Sem dados suficientes ainda para essa quantidade mínima de operações",
                           transform=ax_st.transAxes, ha="center", va="center",
                           color=c["text_muted"], fontsize=10)
            else:
                names = [r[0] for r in rows]
                wrs = [r[1] / r[2] * 100.0 for r in rows]
                colors = [c["success"] if wr >= 55 else (c["danger"] if wr < 45 else c["secondary"])
                          for wr in wrs]
                y_pos = range(len(names))
                ax_st.barh(y_pos, wrs, color=colors, alpha=0.85, zorder=3)
                ax_st.set_yticks(y_pos)
                ax_st.set_yticklabels(names, fontsize=8, color=c["text_muted"])
                ax_st.invert_yaxis()
                ax_st.axvline(50, color=c["border"], linestyle="--", linewidth=0.8)
                ax_st.set_xlim(0, 100)
                ax_st.set_xlabel("Win Rate (%)", color=c["text_muted"], fontsize=8)
                for i, r in enumerate(rows):
                    _, w, tot, pnl = r
                    ax_st.text(101, i, f"{w}/{tot} ops | P&L ${pnl:+.2f}",
                               va="center", ha="left", fontsize=7.5, color=c["text_main"])
                ax_st.set_title("Win Rate por Estratégia — histórico completo",
                                color=c["text_main"], fontsize=10, fontweight="bold")
                ax_st.tick_params(colors=c["text_muted"], labelsize=8)
                for sp in ax_st.spines.values():
                    sp.set_edgecolor(c["border"])
            fig_st.tight_layout()
            canv_st.draw_idle()

        spin.configure(command=_redraw)
        spin.bind("<Return>", _redraw)
        _redraw()

    # =========================================================================
    # HISTÓRICO PERMANENTE
    # =========================================================================

    def show_history_window(self):
        if not HAS_MATPLOTLIB:
            messagebox.showinfo("Aviso", "Instale matplotlib:\npip install matplotlib")
            return
        c    = self.colors
        win  = tk.Toplevel(self.root)
        win.title("📊 Histórico Permanente de Operações")
        win.geometry("1000x700")
        win.configure(bg=c["bg_main"])

        # Header
        header = tk.Frame(win, bg=c["bg_card"], pady=8)
        header.pack(fill="x")
        tk.Label(header, text="📊  HISTÓRICO PERMANENTE",
                 font=("Segoe UI", 14, "bold"),
                 bg=c["bg_card"], fg=c["primary"]).pack(side="left", padx=16)

        # Seletor de período
        ctrl = tk.Frame(win, bg=c["bg_main"], pady=6)
        ctrl.pack(fill="x", padx=16)
        period_var = tk.StringVar(value="week")

        lighter = c["bg_lighter"]
        nb_h    = ttk.Notebook(win)
        nb_h.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        tab_chart = tk.Frame(nb_h, bg=c["bg_card"])
        nb_h.add(tab_chart, text=" 📊 Gráfico ")
        tab_table = tk.Frame(nb_h, bg=c["bg_card"])
        nb_h.add(tab_table, text=" 📋 Todas as Operações ")
        tab_heat = tk.Frame(nb_h, bg=c["bg_card"])
        nb_h.add(tab_heat, text=" 🔥 Heatmap ")
        self._build_performance_heatmap_tab(tab_heat, c)

        fig_h = Figure(facecolor=c["bg_card"])
        fig_h.subplots_adjust(left=0.08, right=0.97, top=0.88, bottom=0.15)
        ax_h  = fig_h.add_subplot(111)
        canv_h = FigureCanvasTkAgg(fig_h, master=tab_chart)
        canv_h.get_tk_widget().pack(fill="both", expand=True)

        def _update_chart(period):
            period_var.set(period)
            data    = self._db_aggregate(period)
            labels  = [r[0] for r in data]
            profits = [r[1] for r in data]
            ax_h.clear()
            ax_h.set_facecolor(lighter)
            ax_h.tick_params(colors=c["text_muted"], labelsize=8)
            for sp in ax_h.spines.values():
                sp.set_edgecolor(c["border"])
            bar_colors = [c["success"] if p >= 0 else c["danger"] for p in profits]
            ax_h.bar(range(len(profits)), profits, color=bar_colors, alpha=0.85, zorder=3)
            cum, acc = [], 0.0
            for p in profits:
                acc += p; cum.append(acc)
            ax2 = ax_h.twinx()
            ax2.plot(range(len(cum)), cum, color=c["secondary"],
                     linewidth=2, linestyle="--", zorder=4)
            ax2.tick_params(colors=c["text_muted"], labelsize=8)
            lbl_map = {"day": "Últimos 30 Dias", "week": "Últimas 12 Semanas", "month": "Últimos 12 Meses"}
            ax_h.set_title(f"Lucro por Período — {lbl_map.get(period,'')}",
                           color=c["text_main"], fontsize=10, fontweight="bold")
            ax_h.set_xticks(range(len(labels)))
            ax_h.set_xticklabels(labels, rotation=45, ha="right", fontsize=7.5)
            ax_h.axhline(0, color=c["border"], linestyle="--", linewidth=0.8)
            canv_h.draw_idle()

        for text, val in [("📅 Últimos 30 dias", "day"), ("📆 Por Semana", "week"), ("🗓️ Por Mês", "month")]:
            tk.Button(ctrl, text=text, bg=c["bg_lighter"], fg="white",
                      relief="flat", padx=10, pady=4, cursor="hand2",
                      font=("Segoe UI", 9, "bold"),
                      command=lambda v=val: _update_chart(v)).pack(side="left", padx=4)

        _update_chart("week")

        # Tabela completa
        cols_h = ("data", "hora", "ativo", "dir", "resultado", "lucro", "info")
        tree_h = ttk.Treeview(tab_table, columns=cols_h, show="headings")
        for col, hdr, w in [("data","Data",90), ("hora","Hora",70), ("ativo","Ativo",100),
                              ("dir","Ordem",60), ("resultado","Status",80),
                              ("lucro","Lucro",90), ("info","Detalhes",260)]:
            tree_h.heading(col, text=hdr)
            tree_h.column(col, width=w, anchor="center")
        sc_h = ttk.Scrollbar(tab_table, orient="vertical", command=tree_h.yview)
        tree_h.configure(yscrollcommand=sc_h.set)
        tree_h.pack(side="left", fill="both", expand=True)
        sc_h.pack(side="right", fill="y")
        tree_h.tag_configure("win",    background="#1b5e20", foreground="white")
        tree_h.tag_configure("loss",   background="#b71c1c", foreground="white")
        tree_h.tag_configure("empate", background="#1a3020", foreground="#ffcc44")  # FIX BUG-UI-C

        all_trades = []
        for date_key, entry in sorted(self.trades_db.items(), reverse=True):
            for t in entry.get("trades", []):
                all_trades.append((date_key, t))
        for date_key, t in all_trades[:1000]:
            _r = t.get("result", "")
            tag = "win" if _r == "WIN" else ("empate" if _r == "EMPATE" else "loss")
            tree_h.insert("", tk.END,
                values=(date_key, t.get("hora",""), t.get("ativo",""),
                        t.get("dir",""), t.get("result",""),
                        t.get("lucro",""), t.get("info","")),
                tags=(tag,))


# =============================================================================
# PONTO DE ENTRADA
# =============================================================================
if __name__ == "__main__":
    multiprocessing.freeze_support()

    if not _HAS_IQ:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(
            "Erro Crítico",
            "A biblioteca 'iqoptionapi' não foi encontrada.\n\n"
            "Instale via terminal:\n"
            "pip install git+https://github.com/lu-yi/iqoptionapi.git")
        sys.exit(1)

    if not _HAS_ENGINE:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(
            "Erro Crítico",
            "Arquivo 'iq_bot_engine.py' não encontrado.\n\n"
            "Certifique-se que ambos os arquivos estão na mesma pasta:\n"
            "  • iq_bot_ui.py\n"
            "  • iq_bot_engine.py")
        sys.exit(1)

    root = tk.Tk()
    app  = IQBotUI(root)
    root.mainloop()