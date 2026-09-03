import sys
import subprocess
import os
import shutil
import time

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def install_package(package, pip_name=None):
    """Instala um pacote via pip se estiver faltando"""
    pip_name = pip_name or package
    print(f"📦 Instalando dependência: {pip_name}...")
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", pip_name])
        print(f"✅ {pip_name} instalado com sucesso.")
    except Exception as e:
        print(f"⚠️ Aviso: Não foi possível instalar {pip_name}. Erro: {e}")


def _ensure_compatible_websocket_client():
    """
    FIX ON_MESSAGE-ARITY: o fork da iqoptionapi usada por este robô define
    WebsocketClient.on_message(self, message) — só 2 parâmetros. A partir da
    versão 0.58.0 da lib "websocket-client", o despachante interno passou a
    SEMPRE injetar a própria instância do WebSocketApp como argumento extra
    em todo callback, mesmo quando ele já é um método bound. Isso quebra a
    conexão logo na primeira mensagem recebida com:
        TypeError: WebsocketClient.on_message() takes 2 positional
        arguments but 3 were given

    Diferente das outras dependências (onde "a versão mais nova" é o
    comportamento certo), aqui precisa ser uma versão FIXA e antiga
    (confirmado: 0.57.0 funciona, 0.58.0+ quebra) — por isso não entra na
    lista genérica de dependencies acima, que só instala se estiver
    faltando e aceita qualquer versão. Rodar esta função sempre garante a
    versão certa mesmo que outra (incompatível) já esteja instalada —
    essencial para builds numa máquina/ambiente novo, onde "pip install
    websocket-client" sem pin puxaria a mais recente e geraria um .exe
    já quebrado.
    """
    TARGET = "0.57.0"
    try:
        import websocket
        current = getattr(websocket, "__version__", None)
    except ImportError:
        current = None

    if current == TARGET:
        print(f"   ✅ websocket-client {TARGET} (versão compatível já instalada)")
        return

    if current:
        print(f"   ⚠️ websocket-client {current} instalado — incompatível com "
              f"o callback da iqoptionapi (quebra a conexão em runtime). "
              f"Fixando em {TARGET}...")
    else:
        print(f"   📦 Instalando websocket-client=={TARGET} (versão compatível, fixa)...")

    try:
        subprocess.check_call([
            sys.executable, "-m", "pip", "install", "--force-reinstall",
            f"websocket-client=={TARGET}"
        ])
        print(f"   ✅ websocket-client=={TARGET} instalado.")
    except Exception as e:
        print(f"   ⚠️ Falha ao fixar websocket-client=={TARGET}: {e}")
        print(f"      → Instale manualmente: pip install websocket-client=={TARGET}")
        print("      → Sem isso, o .exe compilado vai cair no erro de conexão "
              "'on_message() takes 2 positional arguments but 3 were given'.")


def build_executable():
    """
    Gera o executável usando PyInstaller — compatível com IQ Bot v8 Elite.

    Arquitetura do robô (2 arquivos):
        iq_bot_ui.py     ← Ponto de entrada (interface Tkinter)
        iq_bot_engine.py ← Backend de trading (importado pela UI)

    O PyInstaller compila a partir de iq_bot_ui.py e inclui iq_bot_engine.py
    como módulo embutido via --hidden-import.
    """
    print("\n" + "=" * 60)
    print("   GERADOR DE EXECUTÁVEL — IQ BOT v8 ELITE EDITION")
    print("=" * 60)
    print(f"📂 Diretório Atual: {os.getcwd()}")

    # ──────────────────────────────────────────────────────────
    # 1. DEPENDÊNCIAS
    # ──────────────────────────────────────────────────────────
    dependencies = [
        ("PyInstaller", "pyinstaller"),
        ("requests",    "requests"),            # Telegram + TTZ
        ("matplotlib",  "matplotlib"),          # Gráficos de performance  ← OBRIGATÓRIO
        ("PIL",         "Pillow"),              # Suporte a imagens
        ("zoneinfo",    "backports.zoneinfo"),  # Timezone DST (Python < 3.9 fallback)
    ]

    print("\n🔍 [1/5] Verificando e instalando dependências...")
    for import_name, pip_name in dependencies:
        try:
            __import__(import_name)
            print(f"   ✅ {pip_name}")
        except ImportError:
            install_package(import_name, pip_name)
            # Confirma instalação
            try:
                __import__(import_name)
                print(f"   ✅ {pip_name} (recém instalado)")
            except ImportError:
                print(f"   ⚠️ {pip_name} — não pôde importar após instalação.")
                if import_name == "matplotlib":
                    print("      → Execute: pip install matplotlib --upgrade")
                    print("      → O gráfico ficará desabilitado até instalar.")

    # websocket-client é tratado à parte (versão FIXA, não "a mais nova") —
    # ver _ensure_compatible_websocket_client() logo abaixo.
    _ensure_compatible_websocket_client()

    # Bibliotecas de corretora — iqoptionapi e exnovaapi.
    # Nenhuma das duas é obrigatória sozinha: o app funciona com pelo menos uma instalada.
    has_iqoption = False
    has_exnova = False

    # iqoptionapi — instalada via git
    try:
        from iqoptionapi.stable_api import IQ_Option  # noqa: F401
        print("   ✅ iqoptionapi")
        has_iqoption = True
    except ImportError:
        print("📦 Instalando iqoptionapi via git...")
        try:
            subprocess.check_call([
                sys.executable, "-m", "pip", "install",
                "git+https://github.com/lu-yi/iqoptionapi.git"
            ])
            print("   ✅ iqoptionapi instalada via git.")
            has_iqoption = True
        except Exception as e:
            print(f"   ⚠️ Falha ao instalar iqoptionapi: {e}")
            print("   → Instale manualmente: pip install git+https://github.com/lu-yi/iqoptionapi.git")

    # exnovaapi — instalada via git (editável, por causa do bug de empacotamento
    # da pasta exnovaapi/http/ sem __init__.py no repositório upstream)
    def _fix_missing_inits(package_root):
        """
        Percorre package_root e cria __init__.py em qualquer subpasta que
        contenha .py mas não tenha __init__.py. Isso transforma pacotes-
        namespace implícitos (PEP 420) em pacotes regulares — necessário
        porque o PyInstaller (e o import dentro do .exe congelado) não lida
        bem com pacotes-namespace implícitos: collect_submodules/
        collect_data_files podem simplesmente não enxergar os arquivos, e
        mesmo que enxerguem, o import dentro do executável pode falhar em
        tempo de execução. Retorna a lista de pastas corrigidas.
        """
        fixed = []
        for dirpath, dirnames, filenames in os.walk(package_root):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            has_py = any(f.endswith(".py") for f in filenames)
            init_path = os.path.join(dirpath, "__init__.py")
            if has_py and not os.path.exists(init_path):
                open(init_path, "a").close()
                fixed.append(dirpath)
        return fixed

    def _check_and_fix_exnovaapi():
        """
        Tenta importar exnovaapi (instalação existente ou recém-feita) e,
        se conseguir, corrige QUALQUER subpasta sem __init__.py dentro do
        pacote de fato instalado — não só de um clone novo. Isso cobre o
        caso em que a exnovaapi já estava instalada de uma tentativa
        anterior (sem o fix), que era exatamente o motivo do erro
        'exnovaapi não está instalada' aparecer dentro do .exe já compilado.
        """
        try:
            import importlib
            import exnovaapi as _exn_mod
        except ImportError:
            return False

        try:
            roots = list(getattr(_exn_mod, "__path__", []))
            fixed_dirs = []
            for root in roots:
                fixed_dirs.extend(_fix_missing_inits(root))
            if fixed_dirs:
                print(f"   🔧 exnovaapi: {len(fixed_dirs)} pasta(s) sem __init__.py corrigida(s) (pacote-namespace implícito):")
                for d in fixed_dirs:
                    print(f"      + {os.path.join(d, '__init__.py')}")
        except Exception as e:
            print(f"   ⚠️ Não foi possível verificar a estrutura de pacotes da exnovaapi: {e}")

        # Confirma que o submódulo problemático (http/) importa de verdade
        try:
            importlib.invalidate_caches()
            import exnovaapi.http  # noqa: F401
        except Exception as e:
            print(f"   ⚠️ exnovaapi.http ainda não importa corretamente: {e}")
            return False

        return True

    if _check_and_fix_exnovaapi():
        print("   ✅ exnovaapi (estrutura de pacotes verificada/corrigida)")
        has_exnova = True
    else:
        print("📦 Instalando exnovaapi via git (modo editável)...")
        try:
            exnova_dir = os.path.join(os.getcwd(), "_exnovaapi_src")
            if os.path.isdir(exnova_dir):
                # Clone antigo pode estar incompleto/desatualizado — recomeça do zero.
                shutil.rmtree(exnova_dir, ignore_errors=True)
            subprocess.check_call([
                "git", "clone", "https://github.com/CassDs/exnovaapi", exnova_dir
            ])
            # Contorna o bug de empacotamento (falta de __init__.py em http/ e
            # em qualquer outra subpasta que venha a ter o mesmo problema)
            # criando os arquivos faltantes antes de instalar.
            _fix_missing_inits(os.path.join(exnova_dir, "exnovaapi"))
            subprocess.check_call([
                sys.executable, "-m", "pip", "install", "-e", exnova_dir
            ])
            # pip install -e adiciona um caminho novo ao ambiente, mas o
            # processo atual pode não enxergá-lo sem isso:
            if exnova_dir not in sys.path:
                sys.path.insert(0, exnova_dir)
            import importlib
            importlib.invalidate_caches()

            if _check_and_fix_exnovaapi():
                print("   ✅ exnovaapi instalada via git (editável) e verificada.")
                has_exnova = True
            else:
                print("   ⚠️ exnovaapi foi instalada, mas não importou corretamente nesta sessão.")
                print("      → Feche e rode o compiler.py novamente (o pip precisa de um processo novo).")
        except Exception as e:
            print(f"   ⚠️ Falha ao instalar exnovaapi: {e}")
            print("   → Instale manualmente:")
            print("     git clone https://github.com/CassDs/exnovaapi")
            print("     cd exnovaapi && pip install -e .")

    if not has_iqoption and not has_exnova:
        print("\n   ⚠️ Nenhuma biblioteca de corretora foi instalada com sucesso.")
        print("      O executável será gerado, mas nenhuma corretora funcionará em tempo de execução.")
    elif not has_iqoption:
        print("\n   ℹ️ Apenas Exnova disponível — IQ Option não será incluída/funcional.")
    elif not has_exnova:
        print("\n   ℹ️ Apenas IQ Option disponível — Exnova não será incluída/funcional.")
    else:
        print("\n   ✅ Ambas as corretoras (IQ Option e Exnova) disponíveis.")

    # ──────────────────────────────────────────────────────────
    # 2. VERIFICA OS TRÊS ARQUIVOS DO ROBÔ
    # ──────────────────────────────────────────────────────────
    print("\n🔎 [2/5] Verificando arquivos do Robô v8 (3 arquivos necessários)...")

    UI_FILE     = "iq_bot_ui.py"          # Ponto de entrada — interface
    ENGINE_FILE = "iq_bot_engine.py"      # Backend de trading
    CONN_FILE   = "broker_connection.py"  # Camada única de conexão/reconexão (import do engine)

    # ── Arquivo de UI (entrada principal) ────────────────────
    if os.path.exists(UI_FILE):
        print(f"   ✅ Interface encontrada   : {UI_FILE}")
    else:
        # Fallback: busca qualquer arquivo _ui.py na pasta
        candidates = [f for f in os.listdir() if f.endswith("_ui.py")]
        if candidates:
            UI_FILE = candidates[0]
            print(f"   ℹ️ Interface encontrada   : {UI_FILE}")
        else:
            print(f"\n❌ Arquivo de interface não encontrado: {UI_FILE}")
            UI_FILE = input("   Digite o nome do arquivo de interface (ex: iq_bot_ui.py): ").strip().strip('"')

    if not os.path.exists(UI_FILE):
        print("❌ Arquivo de interface não encontrado. Operação cancelada.")
        return

    # ── Arquivo de Engine (backend) ───────────────────────────
    if os.path.exists(ENGINE_FILE):
        print(f"   ✅ Engine encontrado      : {ENGINE_FILE}")
    else:
        candidates = [f for f in os.listdir() if f.endswith("_engine.py")]
        if candidates:
            ENGINE_FILE = candidates[0]
            print(f"   ℹ️ Engine encontrado      : {ENGINE_FILE}")
        else:
            print(f"\n❌ Arquivo de engine não encontrado: {ENGINE_FILE}")
            ENGINE_FILE = input("   Digite o nome do arquivo de engine (ex: iq_bot_engine.py): ").strip().strip('"')

    if not os.path.exists(ENGINE_FILE):
        print("❌ Arquivo de engine não encontrado. Operação cancelada.")
        return

    # ── Arquivo de conexão (broker_connection.py) ────────────
    # FIX MÓDULO-FALTANTE: iq_bot_engine.py faz
    # "from broker_connection import ConnectionManager, ConnState" no topo.
    # Sem incluir este arquivo explicitamente em datas/hiddenimports, o
    # PyInstaller pode não detectar a dependência estaticamente (import
    # dinâmico/condicional em outras partes do bundle) e o .exe compila
    # "com sucesso" mas quebra em runtime com ModuleNotFoundError assim que
    # a UI importa o engine.
    if os.path.exists(CONN_FILE):
        print(f"   ✅ Conexão encontrada     : {CONN_FILE}")
    else:
        candidates = [f for f in os.listdir() if f == "broker_connection.py"]
        if candidates:
            CONN_FILE = candidates[0]
        else:
            print(f"\n❌ Arquivo de conexão não encontrado: {CONN_FILE}")
            CONN_FILE = input(
                "   Digite o nome do arquivo de conexão (ex: broker_connection.py): "
            ).strip().strip('"')

    if not os.path.exists(CONN_FILE):
        print("❌ Arquivo broker_connection.py não encontrado. "
              "Sem ele o engine não importa (ModuleNotFoundError em runtime). "
              "Operação cancelada.")
        return

    # Nome do executável derivado do arquivo de UI
    exe_name = os.path.splitext(UI_FILE)[0]          # "iq_bot_ui"
    exe_name = exe_name.replace("_ui", "").strip("_") # "iq_bot"
    if not exe_name:
        exe_name = "iq_bot_elite"

    # Nome do módulo engine (sem .py) para --hidden-import
    engine_module = os.path.splitext(ENGINE_FILE)[0]  # "iq_bot_engine"
    conn_module = os.path.splitext(CONN_FILE)[0]       # "broker_connection"

    print(f"\n   🎯 Entrada principal : {UI_FILE}")
    print(f"   🔧 Módulo embutido   : {ENGINE_FILE}  (como '{engine_module}')")
    print(f"   🔌 Módulo de conexão : {CONN_FILE}  (como '{conn_module}')")
    print(f"   💾 Nome do .exe      : {exe_name}.exe")

    # ──────────────────────────────────────────────────────────
    # 3. GERA SPEC AUXILIAR para garantir que o engine seja
    #    copiado junto na compilação (add-data garante presença
    #    mesmo que o import não seja detectado estaticamente)
    # ──────────────────────────────────────────────────────────
    print(f"\n📝 [3/5] Gerando spec de compilação...")

    # Separador de path correto por OS
    sep = ";" if sys.platform == "win32" else ":"

    # Datas/hiddenimports por corretora — cada bloco só entra se a lib
    # correspondente estiver de fato instalada (evita o Analysis do
    # PyInstaller falhar tentando coletar um pacote inexistente).
    broker_datas_lines = []
    broker_hiddenimports_lines = []

    if has_iqoption:
        broker_datas_lines.append("*collect_data_files('iqoptionapi'),")
        broker_hiddenimports_lines.append("*collect_submodules('iqoptionapi'),")
        broker_hiddenimports_lines.append("'iqoptionapi',")
        broker_hiddenimports_lines.append("'iqoptionapi.stable_api',")

    if has_exnova:
        broker_datas_lines.append("*collect_data_files('exnovaapi'),")
        broker_hiddenimports_lines.append("*collect_submodules('exnovaapi'),")
        broker_hiddenimports_lines.append("'exnovaapi',")
        broker_hiddenimports_lines.append("'exnovaapi.stable_api',")
        broker_hiddenimports_lines.append("'exnovaapi.http',")

    # Indentação (8 espaços) aplicada manualmente linha a linha, e não via
    # f-string com indent embutido, para não quebrar a sintaxe do .spec
    # quando as listas estiverem vazias (nenhuma corretora instalada).
    broker_datas_block = "\n".join(f"        {line}" for line in broker_datas_lines)
    broker_hiddenimports_block = "\n".join(f"        {line}" for line in broker_hiddenimports_lines)

    spec_content = f"""# -*- mode: python ; coding: utf-8 -*-
# Auto-gerado pelo compiler.py do IQ Bot v8 Elite

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

block_cipher = None

a = Analysis(
    ['{UI_FILE}'],
    pathex=['.'],
    binaries=[],
    datas=[
        ('{ENGINE_FILE}', '.'),   # engine copiado para a raiz do bundle
        ('{CONN_FILE}', '.'),     # módulo de conexão copiado para a raiz do bundle
{broker_datas_block}
    ],
    hiddenimports=[
        '{engine_module}',
        '{conn_module}',
{broker_hiddenimports_block}
        'websocket',
        'websocket._abnf',
        'websocket._core',
        'websocket._exceptions',
        'websocket._handshake',
        'websocket._http',
        'websocket._logging',
        'websocket._socket',
        'websocket._ssl_compat',
        'websocket._utils',
        'requests',
        'requests.adapters',
        'requests.auth',
        'requests.cookies',
        'requests.exceptions',
        'requests.models',
        'requests.sessions',
        'matplotlib',
        'matplotlib.backends',
        'matplotlib.backends.backend_tkagg',
        'matplotlib.backends.backend_agg',
        'matplotlib.figure',
        'matplotlib.pyplot',
        'matplotlib.ticker',
        'matplotlib.gridspec',
        'matplotlib.colors',
        'matplotlib.patches',
        'matplotlib.font_manager',
        'PIL',
        'PIL._tkinter_finder',
        'PIL.Image',
        'PIL.ImageTk',
        'tkinter',
        'tkinter.ttk',
        'tkinter.messagebox',
        'tkinter.filedialog',
        'tkinter.scrolledtext',
        'zoneinfo',
        'backports.zoneinfo',
        'urllib.request',
        'urllib.parse',
        'queue',
        'threading',
        'json',
        'socket',
        'math',
        'datetime',
        'csv',
        'logging',
    ],
    hookspath=[],
    hooksconfig={{}},
    runtime_hooks=[],
    excludes=[
        'customtkinter',   # não usado no v8 Elite (usa tkinter puro)
        'PyQt5', 'PyQt6', 'PySide2', 'PySide6',
        'scipy', 'pandas',
        # numpy NÃO excluído pois matplotlib depende dele
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='{exe_name}',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,     # sem janela de terminal
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
"""
    spec_file = f"{exe_name}.spec"
    with open(spec_file, "w", encoding="utf-8") as f:
        f.write(spec_content)
    print(f"   ✅ Spec gerado: {spec_file}")

    # ──────────────────────────────────────────────────────────
    # 4. COMPILA COM PYINSTALLER via spec
    # ──────────────────────────────────────────────────────────
    # ── Build isolado: não apaga/substitui executáveis antigos ───────────────
    build_tag = time.strftime("%Y%m%d_%H%M%S")
    dist_dir = os.path.join("dist", f"{exe_name}_{build_tag}")
    build_dir = os.path.join("build", f"{exe_name}_{build_tag}")
    print(f"\n🔓 Build isolado: nenhum executável antigo será fechado ou removido.")
    print(f"   📁 Saída desta compilação: {dist_dir}")

    print(f"\n⚙️ [4/5] Compilando: {UI_FILE} + {ENGINE_FILE}")
    print("   (Isso pode levar alguns minutos — não feche a janela!)\n")

    pyinstaller_args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--clean",           # Limpa cache antes de compilar
        "--noconfirm",       # Não pergunta se quer sobrescrever dist/
        "--distpath", dist_dir,
        "--workpath", build_dir,
        spec_file,
    ]

    try:
        subprocess.check_call(pyinstaller_args)

        print("\n" + "=" * 60)
        print("✅ [5/5] COMPILAÇÃO FINALIZADA COM SUCESSO!")
        print("=" * 60)
        dist_path = os.path.join(dist_dir, f"{exe_name}.exe")
        if os.path.exists(dist_path):
            size_mb = os.path.getsize(dist_path) / (1024 * 1024)
            print(f"\n💎 Executável pronto : {dist_path}  ({size_mb:.1f} MB)")
            try:
                dest = f"{exe_name}.exe"
                shutil.copy(dist_path, dest)
                print(f"📂 Cópia na pasta atual: {dest}")
            except Exception as e:
                print(f"⚠️ Não foi possível copiar para a raiz: {e}")
                print(f"   Use o executável gerado em: {dist_path}")

            print("\n📋 Arquivos incluídos no executável:")
            print(f"   • {UI_FILE}     (interface principal)")
            print(f"   • {ENGINE_FILE} (engine de trading)")
            print(f"   • {CONN_FILE} (conexão/reconexão com a corretora)")
            print(f"\n✅ O arquivo {exe_name}.exe é autocontido — basta distribuí-lo.")
        else:
            print(f"\n⚠️ Processo finalizado, mas .exe não encontrado em '{dist_dir}'.")
            print("Verifique os erros de compilação acima.")

    except subprocess.CalledProcessError:
        print("\n❌ FALHA NA COMPILAÇÃO.")
        print("Dicas:")
        print("  1. Verifique se não há erros de sintaxe nos arquivos do robô")
        print("  2. Rode: pip install pyinstaller --upgrade")
        print("  3. Exclua as pastas 'build/' e 'dist/' e rode novamente")
        print(f"  4. Para depurar manualmente: pyinstaller --onefile {UI_FILE}")
    except FileNotFoundError:
        print("\n❌ PyInstaller não encontrado no PATH.")
        print("Instale com: pip install pyinstaller")
    except Exception as e:
        print(f"\n❌ Erro Inesperado: {e}")


if __name__ == "__main__":
    build_executable()
    input("\nPressione ENTER para encerrar...")