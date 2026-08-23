"""
Vendas Pro - Marketplace Bot (v2)
==================================
Automação para criar anúncios no Facebook Marketplace a partir de um
banco de produtos cadastrados na própria interface.

Novidades v2:
  - Memória de fotos: nunca repete fotos já usadas em postagens anteriores.
  - Remoção de anúncios: localiza e exclui anúncios já publicados.
  - Renovação de anúncios: renova anúncios com 7+ dias de vida para voltar ao topo.
  - Análise de desempenho: coleta e exibe métricas (cliques, visualizações) de cada anúncio.

Fluxo principal:
1. Cadastre produtos na aba "Produtos" (título, preço, categoria,
   condição/estado, descrição, tags, pasta de fotos).
2. Marque quais produtos quer postar e clique em "Iniciar Automação".
3. O navegador abre no Facebook. Se não estiver logado, o programa espera
   você fazer login manualmente (não digitamos sua senha em nenhum momento).
4. Depois do login, o bot cria um anúncio para cada produto selecionado,
   escolhendo fotos ainda não utilizadas, preenchendo os campos e publicando.

Autor: gerado com apoio do Claude (Anthropic).
"""

import os
import re
import sys
import json
import time
import random
import shutil
import socket
import difflib
import tempfile
import zipfile
import platform
import subprocess
import urllib.request
import sqlite3
import threading
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timedelta
from tkinter import filedialog

import customtkinter as ctk
from playwright.sync_api import sync_playwright

# ── Aparência ────────────────────────────────────────────────────────────────
ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

# ── Paleta de design ─────────────────────────────────────────────────────────
# Identidade "Vendas Pro": um verde-jade (crescimento/vendas ativas) como
# assinatura, com um dourado reservado só pra preço/valor — em vez do
# azul-genérico de qualquer app de IA. Fundo em camadas frias e bem escuras
# para as fotos de produto (o conteúdo real) serem sempre o ponto mais claro.
BG_BASE       = "#0a0d12"   # fundo geral da janela
BG_SIDEBAR    = "#0f131a"   # painel direito / sidebar
BG_CARD       = "#151a23"   # cards de produto / anúncio
BG_CARD_ALT   = "#11151c"   # card alternado (anúncios removidos)
BG_CARD_HOVER = "#1b2129"   # estado de destaque de um card
BG_HEADER     = "#131822"   # cabeçalho interno das abas / toolbars
BG_INPUT      = "#1a212c"   # campos de entrada

# Acentos
ACCENT        = "#22b8a1"   # jade — ação principal, marca
ACCENT_HOVER  = "#1a9686"
GREEN         = "#3ddc84"   # sucesso / ativo
GREEN_HOVER   = "#22c366"
RED           = "#f0554a"   # perigo / remover
RED_HOVER     = "#d8392f"
AMBER         = "#f5a524"   # aviso / elegível para renovação
GOLD          = "#f2c94c"   # exclusivo para preço / valor — nunca use p/ outra coisa
PURPLE        = "#9b8cf2"   # métricas / desempenho

# Texto
TXT_PRIMARY   = "#eef1f5"   # texto principal
TXT_MUTED     = "#79879a"   # texto secundário
TXT_FAINT     = "#4a5665"   # legendas / texto terciário
TXT_LINK      = "#4dd6c3"   # links / URLs

# Bordas / separadores
BORDER        = "#212832"
BORDER_SOFT   = "#1a212b"

# ── Escala de espaçamento e forma ─────────────────────────────────────────────
SPACE_XS, SPACE_SM, SPACE_MD, SPACE_LG, SPACE_XL = 4, 8, 12, 18, 28
RADIUS_SM, RADIUS_MD, RADIUS_LG, RADIUS_PILL = 6, 10, 14, 999

APP_VERSION = "2.1"

# ── Auto-atualização ───────────────────────────────────────────────────────
# Hoje toda melhoria exige reenviar o .exe na mão pra cada cliente. Pra
# resolver isso: hospede um arquivo .json simples em qualquer lugar (um
# "raw" do GitHub, um link direto do seu site, um bucket S3 etc.) com este
# formato:
#   {"versao": "2.2", "url_download": "https://.../VendasPro.exe",
#    "notas": "O que mudou nessa versão"}
# e cole a URL desse .json na constante abaixo. A cada nova versão, você só
# precisa: 1) subir o novo .exe, 2) atualizar "versao" e "url_download" no
# .json, 3) subir o build com o novo APP_VERSION. O app de cada cliente
# confere sozinho ao abrir e se oferece pra baixar e instalar.
# Deixe em branco ("") para desativar a checagem de atualização.
UPDATE_MANIFEST_URL = ""


def _versao_para_tupla(v):
    """'2.10.1' -> (2, 10, 1) — pra comparar versões numericamente em vez
    de por texto (onde '2.9' pareceria "maior" que '2.10')."""
    partes = []
    for pedaco in re.split(r'[.\-]', str(v)):
        m = re.match(r'\d+', pedaco)
        partes.append(int(m.group()) if m else 0)
    return tuple(partes) if partes else (0,)


def _versao_mais_nova(remota, local):
    return _versao_para_tupla(remota) > _versao_para_tupla(local)


def _normalizar_preco(texto):
    """Converte o que o usuário digitou no campo Preço para um formato
    numérico consistente (ex.: '150', '150,90', 'R$ 150,90', '1.250,00' ->
    '150.00' padrão com ponto). Isso protege usuários leigos que digitam
    'R$', 'reais' ou usam vírgula decimal (padrão BR) sem perceber que o
    campo espera só o número.

    Retorna a string normalizada (ex.: '150.90') ou None se não for
    possível reconhecer nenhum número válido no texto digitado.
    """
    if not texto:
        return None
    limpo = texto.strip()
    # Remove tudo que não seja dígito, vírgula, ponto ou espaço (ex.: "R$", "reais")
    limpo = re.sub(r'[^\d.,]', '', limpo)
    if not limpo:
        return None

    # Padrão BR "1.250,90" -> ponto é separador de milhar, vírgula é decimal
    if ',' in limpo and '.' in limpo:
        limpo = limpo.replace('.', '').replace(',', '.')
    elif ',' in limpo:
        # Só vírgula: trata como separador decimal ("150,90" -> "150.90")
        limpo = limpo.replace(',', '.')
    # Só ponto (ou nada): já está no formato certo ("150.90" ou "150")

    try:
        valor = float(limpo)
    except ValueError:
        return None
    if valor < 0:
        return None
    # Formata com 2 casas se tiver centavos, senão mantém número inteiro limpo
    if valor == int(valor):
        return str(int(valor))
    return f"{valor:.2f}"


def F(size=13, weight="normal", family=None):
    """Atalho para fontes consistentes com a escala tipográfica do app."""
    size = round(size)  # tkinter.font só aceita tamanho inteiro
    if family:
        return ctk.CTkFont(size=size, weight=weight, family=family)
    return ctk.CTkFont(size=size, weight=weight)


def _mix(hex_fg, hex_bg, amount):
    """Mistura uma cor de destaque com o fundo — gera o tom suave de um chip/pill."""
    def h2rgb(h):
        h = h.lstrip('#')
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    c1, c2 = h2rgb(hex_fg), h2rgb(hex_bg)
    mixed = tuple(int(c1[i] * (1 - amount) + c2[i] * amount) for i in range(3))
    return "#%02x%02x%02x" % mixed


def pill(parent, text, color, bg=None, size=10):
    """Selo arredondado — usado pra status, categorias e contadores no lugar
    dos antigos 'CTkFrame com texto espremido' espalhados pelo app."""
    frame = ctk.CTkFrame(parent, fg_color=bg or _mix(color, BG_CARD, 0.82),
                          corner_radius=RADIUS_PILL)
    ctk.CTkLabel(frame, text=text, font=F(size, "bold"),
                 text_color=color).pack(padx=10, pady=2)
    return frame


def elevated_card(parent, **kwargs):
    """Card com fundo elevado e cantos arredondados — unidade visual base do app."""
    defaults = dict(fg_color=BG_CARD, corner_radius=RADIUS_MD,
                     border_width=1, border_color=BORDER_SOFT)
    defaults.update(kwargs)
    return ctk.CTkFrame(parent, **defaults)


def stat_card(parent, icon, label, value, color=ACCENT):
    """Cartão de indicador (KPI) — usado nos cabeçalhos das abas pra dar
    uma leitura imediata do estado do negócio, tipo painel de loja."""
    card = elevated_card(parent, fg_color=BG_HEADER)
    inner = ctk.CTkFrame(card, fg_color="transparent")
    inner.pack(padx=14, pady=10, fill="both", expand=True)
    top = ctk.CTkFrame(inner, fg_color="transparent")
    top.pack(anchor="w")
    ctk.CTkLabel(top, text=icon, font=F(13)).pack(side="left")
    ctk.CTkLabel(top, text=label.upper(), font=F(9, "bold"),
                 text_color=TXT_FAINT).pack(side="left", padx=(6, 0))
    value_lbl = ctk.CTkLabel(inner, text=str(value), font=F(21, "bold"),
                              text_color=color)
    value_lbl.pack(anchor="w", pady=(2, 0))
    card.value_label = value_lbl
    return card


def empty_state(parent, icon, title, subtitle=""):
    """Estado vazio com hierarquia visual — substitui o texto cinza solto
    que passava a impressão de app quebrado quando não havia dados ainda."""
    wrap = ctk.CTkFrame(parent, fg_color="transparent")
    wrap.pack(pady=56)
    ctk.CTkLabel(wrap, text=icon, font=F(36)).pack()
    ctk.CTkLabel(wrap, text=title, font=F(14, "bold"),
                 text_color=TXT_PRIMARY).pack(pady=(12, 3))
    if subtitle:
        ctk.CTkLabel(wrap, text=subtitle, font=F(11),
                     text_color=TXT_MUTED, justify="center").pack()
    return wrap


# ── Diálogos no padrão visual do app ──────────────────────────────────────────
# Antes o app usava tkinter.messagebox — janelas cinza do sistema operacional
# que quebravam totalmente a identidade visual escura em qualquer clique de
# confirmação. Essas duas funções substituem showinfo/showwarning/showerror/
# askyesno por um diálogo com a mesma cara do resto do produto.
class _DialogoTema(ctk.CTkToplevel):
    def __init__(self, master, titulo, mensagem, icone, botoes):
        super().__init__(master)
        self.title(titulo)
        self.configure(fg_color=BG_SIDEBAR)
        self.resizable(False, False)
        self.transient(master)
        self.attributes("-topmost", True)
        self.result = False

        wrap = ctk.CTkFrame(self, fg_color="transparent")
        wrap.pack(padx=24, pady=20, fill="both", expand=True)

        head = ctk.CTkFrame(wrap, fg_color="transparent")
        head.pack(fill="x", anchor="w")
        ctk.CTkLabel(head, text=icone, font=F(22)).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(head, text=titulo, font=F(15, "bold"),
                     text_color=TXT_PRIMARY, wraplength=300, justify="left"
                     ).pack(side="left", anchor="w")

        ctk.CTkLabel(wrap, text=mensagem, font=F(12), text_color=TXT_MUTED,
                     wraplength=350, justify="left").pack(fill="x", pady=(14, 20))

        botoes_frame = ctk.CTkFrame(wrap, fg_color="transparent")
        botoes_frame.pack(fill="x")
        for texto, valor, cor_btn, hover, primario in botoes:
            ctk.CTkButton(
                botoes_frame, text=texto, width=112, height=34, corner_radius=RADIUS_SM,
                fg_color=cor_btn, hover_color=hover,
                text_color="white" if primario else TXT_PRIMARY,
                border_width=0 if primario else 1, border_color=BORDER,
                font=F(12, "bold"),
                command=lambda v=valor: self._fechar(v)
            ).pack(side="right", padx=(8, 0))

        self.protocol("WM_DELETE_WINDOW", lambda: self._fechar(False))
        self.bind("<Escape>", lambda e: self._fechar(False))
        self.after(10, self._preparar)

    def _preparar(self):
        self.update_idletasks()
        m = self.master
        x = m.winfo_rootx() + (m.winfo_width() - self.winfo_width()) // 2
        y = m.winfo_rooty() + (m.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self.grab_set()
        self.focus_force()

    def _fechar(self, valor):
        self.result = valor
        try:
            self.grab_release()
        except Exception:
            pass
        self.destroy()


def ui_confirm(master, titulo, mensagem, texto_confirmar="Confirmar", perigo=False):
    """Substitui messagebox.askyesno com o visual do app. Retorna True/False."""
    cor   = RED if perigo else ACCENT
    hover = RED_HOVER if perigo else ACCENT_HOVER
    dlg = _DialogoTema(master, titulo, mensagem, "⚠️" if perigo else "❓", [
        ("Cancelar", False, BG_INPUT, BORDER, False),
        (texto_confirmar, True, cor, hover, True),
    ])
    master.wait_window(dlg)
    return dlg.result


def ui_aviso(master, titulo, mensagem, tipo="info"):
    """Substitui messagebox.showinfo / showwarning / showerror."""
    icones = {"info": "ℹ️", "sucesso": "✅", "aviso": "⚠️", "erro": "⛔"}
    cores  = {"info": ACCENT, "sucesso": GREEN, "aviso": AMBER, "erro": RED}
    cor = cores.get(tipo, ACCENT)
    dlg = _DialogoTema(master, titulo, mensagem, icones.get(tipo, "ℹ️"), [
        ("OK", True, cor, cor, True),
    ])
    master.wait_window(dlg)
    return dlg.result


class _DialogoCopiarProduto(ctk.CTkToplevel):
    """Diálogo pra escolher para quais outras contas copiar um produto.
    Permite marcar várias contas de uma vez (copiar pra 3 contas = 1 clique)."""

    def __init__(self, master, titulo_produto, contas_disponiveis):
        super().__init__(master)
        self.title("Copiar produto")
        self.configure(fg_color=BG_SIDEBAR)
        self.resizable(False, False)
        self.transient(master)
        self.attributes("-topmost", True)
        self.result = None  # lista de ids de conta escolhidos, ou None se cancelado
        self._vars = {}

        wrap = ctk.CTkFrame(self, fg_color="transparent")
        wrap.pack(padx=24, pady=20, fill="both", expand=True)

        head = ctk.CTkFrame(wrap, fg_color="transparent")
        head.pack(fill="x", anchor="w")
        ctk.CTkLabel(head, text="📤", font=F(22)).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(head, text="Copiar produto para outra conta", font=F(15, "bold"),
                     text_color=TXT_PRIMARY, wraplength=320, justify="left"
                     ).pack(side="left", anchor="w")

        titulo_curto = titulo_produto[:60] + "…" if len(titulo_produto) > 60 else titulo_produto
        ctk.CTkLabel(wrap, text=f"Copiar \"{titulo_curto}\" para:",
                     font=F(12), text_color=TXT_MUTED,
                     wraplength=340, justify="left").pack(fill="x", pady=(14, 10))

        lista = ctk.CTkFrame(wrap, fg_color=BG_CARD, corner_radius=RADIUS_MD)
        lista.pack(fill="x", pady=(0, 6))
        for c in contas_disponiveis:
            v = ctk.BooleanVar(value=False)
            self._vars[c['id']] = v
            ctk.CTkCheckBox(lista, text=c['nome'], variable=v,
                             fg_color=ACCENT, hover_color=ACCENT_HOVER,
                             checkmark_color=BG_BASE, border_color=BORDER,
                             font=F(12)).pack(anchor="w", padx=14, pady=6)

        ctk.CTkLabel(wrap, text="As fotos são copiadas fisicamente para a nova conta — "
                                 "funciona mesmo se as contas forem usadas em computadores "
                                 "diferentes. O produto chega como \"Pendente\" na outra conta.",
                     font=F(10), text_color=TXT_FAINT, wraplength=340,
                     justify="left").pack(fill="x", pady=(4, 16))

        botoes_frame = ctk.CTkFrame(wrap, fg_color="transparent")
        botoes_frame.pack(fill="x")
        ctk.CTkButton(botoes_frame, text="Copiar", width=112, height=34, corner_radius=RADIUS_SM,
                      fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="white",
                      font=F(12, "bold"), command=self._confirmar
                      ).pack(side="right", padx=(8, 0))
        ctk.CTkButton(botoes_frame, text="Cancelar", width=112, height=34, corner_radius=RADIUS_SM,
                      fg_color=BG_INPUT, hover_color=BORDER, text_color=TXT_PRIMARY,
                      border_width=1, border_color=BORDER, font=F(12, "bold"),
                      command=self._cancelar).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self._cancelar)
        self.bind("<Escape>", lambda e: self._cancelar())
        self.after(10, self._preparar)

    def _preparar(self):
        self.update_idletasks()
        m = self.master
        x = m.winfo_rootx() + (m.winfo_width() - self.winfo_width()) // 2
        y = m.winfo_rooty() + (m.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self.grab_set()
        self.focus_force()

    def _confirmar(self):
        self.result = [cid for cid, v in self._vars.items() if v.get()]
        self._fechar()

    def _cancelar(self):
        self.result = None
        self._fechar()

    def _fechar(self):
        try:
            self.grab_release()
        except Exception:
            pass
        self.destroy()


# ── Tradução de erros técnicos para linguagem humana ──────────────────────────
# O cliente final não sabe o que é "TimeoutError" ou "net::ERR_CONNECTION_
# RESET" — ele só quer saber o que aconteceu e o que fazer. Esta função olha
# pro tipo/texto da exceção e devolve (mensagem_amigavel, detalhe_tecnico).
# O detalhe técnico continua disponível (numa linha separada e discreta no
# log) pra quando o problema precisar ser reportado pra quem dá suporte.
def humanizar_erro(e):
    tipo   = type(e).__name__
    texto  = str(e) or tipo
    baixo  = texto.lower()

    if "timeout" in baixo or "timeout" in tipo.lower():
        amigavel = ("o Facebook demorou demais para responder. Geralmente é "
                     "internet lenta ou instável — confira sua conexão e tente de novo.")
    elif any(s in baixo for s in ("net::err", "econnrefused", "econnreset",
                                   "name_not_resolved", "internet_disconnected")):
        amigavel = "não foi possível conectar à internet. Verifique sua conexão e tente novamente."
    elif "target closed" in baixo or "browser has been closed" in baixo or "connection closed" in baixo:
        amigavel = ("o navegador foi fechado antes da tarefa terminar. Evite fechar "
                     "a janela do navegador enquanto o bot está trabalhando.")
    elif isinstance(e, FileNotFoundError) or "no such file" in baixo or "cannot find the file" in baixo:
        amigavel = ("não encontrei um arquivo ou pasta necessário (provavelmente a pasta "
                     "de fotos de algum produto). Confira o caminho cadastrado no produto.")
    elif isinstance(e, PermissionError) or "permission denied" in baixo:
        amigavel = ("sem permissão para acessar um arquivo ou pasta. Feche outros "
                     "programas que possam estar usando o arquivo e tente novamente.")
    elif isinstance(e, sqlite3.OperationalError) or "database is locked" in baixo:
        amigavel = ("o banco de dados local está ocupado. Feche outras janelas ou "
                     "cópias do programa que estejam abertas e tente novamente.")
    elif any(s in baixo for s in ("login", "logged out", "log in", "checkpoint")):
        amigavel = "parece que a sessão do Facebook caiu. Faça login novamente quando o navegador abrir."
    elif "strict mode" in baixo or ("element" in baixo and ("not found" in baixo or "not visible" in baixo)):
        amigavel = ("o Facebook mudou algo na tela ou demorou pra carregar e o bot não "
                     "encontrou um botão/campo esperado. Tentar de novo costuma resolver; "
                     "se continuar acontecendo, me avise.")
    else:
        amigavel = ("aconteceu um erro inesperado nessa etapa. Tentar novamente costuma "
                     "resolver; se persistir, envie o detalhe técnico abaixo pra quem cuida do bot.")

    return amigavel, f"{tipo}: {texto}"


CATEGORIAS = [
    "Ferramentas",
    "Móveis",
    "Jardim",
    "Eletrodomésticos",
    "Artigos para casa",
    "Entretenimento (Livros, Filmes, Música)",
    "Videogames",
    "Roupas e calçados masculinos",
    "Roupas e calçados femininos",
    "Joias e acessórios",
    "Bolsas e malas",
    "Saúde e beleza",
    "Bebê e criança",
    "Brinquedos e jogos",
    "Pet shop (Artigos para animais)",
    "Eletrônicos e computadores",
    "Celulares",
    "Peças automotivas",
    "Esporte e atividades ao ar livre",
    "Instrumentos musicais",
    "Antiguidades e colecionáveis",
    "Artes e artesanato",
    "Diversos",
]
CONDICOES = ["Novo", "Usado - como novo", "Usado - bom estado", "Usado - regular"]

EXTENSOES_IMG = (".jpg", ".jpeg", ".png", ".webp")

def _diretorio_base():
    """Retorna a pasta onde o app 'mora', independente do diretório de
    trabalho (cwd) de onde foi lançado.

    BUG CORRIGIDO: antes, CONTAS_DB/DB_PATH/PERFIL_DIR eram caminhos
    relativos resolvidos contra o cwd do processo. Se o programa fosse
    aberto via atalho, pelo Explorer, ou de outra pasta, o cwd mudava e
    o sqlite3 criava/abria bancos NOVOS E VAZIOS sem avisar — dando a
    impressão de que produtos e anúncios "desapareceram".
    """
    import sys
    if getattr(sys, "frozen", False):
        # Executável empacotado (ex.: PyInstaller) — usa a pasta do .exe
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))

BASE_DIR   = _diretorio_base()
CONTAS_DB  = os.path.join(BASE_DIR, "contas.db")      # banco central que lista as contas cadastradas
DB_PATH    = os.path.join(BASE_DIR, "produtos.db")    # fallback — será sobrescrito pela conta ativa
PERFIL_DIR = os.path.join(BASE_DIR, "perfil_bot")     # fallback — será sobrescrito pela conta ativa
LOGS_DIR   = os.path.join(BASE_DIR, "logs")           # log de execução salvo em arquivo, por dia

# Quando empacotado como .exe (veja build/criar_executavel.bat), o Chromium
# do Playwright vai embutido junto — isso aponta a biblioteca pra usar essa
# cópia embutida em vez de procurar (ou tentar baixar) um Chromium do
# sistema, que o cliente final não vai ter.
if getattr(sys, "frozen", False):
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = os.path.join(
        getattr(sys, "_MEIPASS", BASE_DIR), "ms-playwright")

# CORREÇÃO (bug do "Chromium não encontrado" com diagnóstico dizendo OK):
# a API síncrona do Playwright (sync_playwright()) não é segura para ser
# chamada por duas threads ao mesmo tempo. Como o app roda a checagem de
# saúde do sistema numa thread e a automação (que também confere/abre o
# Chromium) em outra, as duas podiam colidir se rodassem no mesmo instante
# — daí o diagnóstico dizer "tudo certo" e a automação, no mesmo segundo,
# dizer "Chromium não encontrado". Este lock garante que só uma parte do
# programa fale com o driver do Playwright por vez.
# RLock (reentrante) e não Lock comum: _abrir_browser_logado roda dentro
# de um "with PLAYWRIGHT_LOCK, sync_playwright()" e, de dentro dele, chama
# _chromium_instalado() de novo como rede de segurança — que tentaria pegar
# o lock outra vez na MESMA thread. Com Lock() normal isso trava pra
# sempre (deadlock); com RLock() a mesma thread pode reentrar sem travar,
# e continua bloqueando entre threads diferentes, que era o objetivo.
PLAYWRIGHT_LOCK = threading.RLock()


# ════════════════════════════════════════════════════════════════════════════
# GERENCIADOR DE CONTAS
# ════════════════════════════════════════════════════════════════════════════
def _contas_conn():
    conn = sqlite3.connect(CONTAS_DB)
    conn.row_factory = sqlite3.Row
    return conn

def contas_setup():
    """Cria a tabela de contas no banco central, se não existir."""
    with _contas_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS contas (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                nome        TEXT NOT NULL UNIQUE,
                db_path     TEXT NOT NULL,
                perfil_dir  TEXT NOT NULL,
                criada_em   TEXT NOT NULL
            )
        """)
        conn.commit()

def _resolver_path_legado(path_salvo):
    """Resolve um path que pode ter sido salvo como relativo (bug antigo).

    Procura, nesta ordem:
      1. O próprio path, se já for absoluto e existir.
      2. BASE_DIR + nome do arquivo/pasta.
      3. cwd atual + nome do arquivo/pasta (caso o processo tenha sido
         iniciado, nesta execução, na mesma pasta de antes — evita
         "perder de vista" um banco real que ainda não foi migrado).

    Se nenhum existir ainda (ex.: primeira vez), retorna o path em
    BASE_DIR — local definitivo para todas as próximas execuções.
    """
    if os.path.isabs(path_salvo) and os.path.exists(path_salvo):
        return path_salvo

    nome = os.path.basename(path_salvo.rstrip("/\\"))
    candidato_base = os.path.join(BASE_DIR, nome)
    if os.path.exists(candidato_base):
        return candidato_base

    candidato_cwd = os.path.join(os.getcwd(), nome)
    if os.path.exists(candidato_cwd):
        return candidato_cwd

    return candidato_base


def contas_listar():
    """Lista as contas, migrando automaticamente paths relativos antigos
    (de antes da correção do bug de cwd) para absolutos.
    """
    with _contas_conn() as conn:
        contas = [dict(r) for r in conn.execute("SELECT * FROM contas ORDER BY id ASC")]

    for c in contas:
        novo_db     = _resolver_path_legado(c["db_path"])
        novo_perfil = _resolver_path_legado(c["perfil_dir"])
        if novo_db != c["db_path"] or novo_perfil != c["perfil_dir"]:
            with _contas_conn() as conn:
                conn.execute(
                    "UPDATE contas SET db_path=?, perfil_dir=? WHERE id=?",
                    (novo_db, novo_perfil, c["id"])
                )
                conn.commit()
            c["db_path"], c["perfil_dir"] = novo_db, novo_perfil

    return contas

def contas_inserir(nome):
    """Cria uma nova conta com nome único e retorna o dict da conta."""
    import re
    slug = re.sub(r'[^a-zA-Z0-9_]', '_', nome.strip().lower())[:30]
    # Paths absolutos (ancorados em BASE_DIR) — ver _diretorio_base() para o motivo.
    db_path    = os.path.join(BASE_DIR, f"conta_{slug}.db")
    perfil_dir = os.path.join(BASE_DIR, f"perfil_{slug}")
    agora      = datetime.now().strftime("%d/%m/%Y %H:%M")
    with _contas_conn() as conn:
        conn.execute(
            "INSERT INTO contas (nome, db_path, perfil_dir, criada_em) VALUES (?,?,?,?)",
            (nome.strip(), db_path, perfil_dir, agora)
        )
        conn.commit()
    return {"nome": nome.strip(), "db_path": db_path, "perfil_dir": perfil_dir}

def contas_deletar(conta_id):
    with _contas_conn() as conn:
        conn.execute("DELETE FROM contas WHERE id=?", (conta_id,))
        conn.commit()

def contas_renomear(conta_id, novo_nome):
    with _contas_conn() as conn:
        conn.execute("UPDATE contas SET nome=? WHERE id=?", (novo_nome.strip(), conta_id))
        conn.commit()


# ════════════════════════════════════════════════════════════════════════════
# BANCO DE DADOS
# ════════════════════════════════════════════════════════════════════════════
# db_path ativo para a sessão (atualizado quando o usuário troca de conta)
_active_db_path = DB_PATH

@contextmanager
def db_conn(db_path=None):
    """Abre conexão com o banco da conta ativa (ou o path passado explicitamente).

    BUG CORRIGIDO: antes esta função só devolvia o objeto sqlite3.Connection
    cru. Usar `with db_conn() as conn:` nesse caso aciona o context manager
    NATIVO do sqlite3, que só dá commit/rollback — ele NUNCA fecha a conexão.
    Como o app tem esse padrão em ~30 lugares (incluindo loops que rodam
    indefinidamente, como o agendador a cada 30s e a coleta de métricas),
    isso vazava uma conexão/descritor de arquivo por chamada. Em uso
    contínuo (o app foi feito pra ficar aberto rodando o dia todo), isso
    eventualmente estoura o limite de arquivos abertos do sistema e o app
    trava ou passa a falhar em operações de banco sem motivo aparente.

    Agora db_conn() é ele mesmo o context manager: fecha a conexão sempre
    ao sair do bloco `with`, e continua dando commit automático em caso de
    sucesso (e rollback em caso de exceção), preservando o comportamento
    esperado no resto do código.
    """
    path = db_path or _active_db_path
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def set_active_db(path):
    """Define o banco ativo globalmente (chamado ao trocar de conta)."""
    global _active_db_path
    _active_db_path = path


def db_setup():
    """Cria/migra todas as tabelas necessárias para o banco da conta ativa."""
    with db_conn() as conn:
        # ── tabela principal de produtos ─────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS produtos (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                titulo        TEXT NOT NULL,
                preco         TEXT NOT NULL,
                categoria     TEXT,
                condicao      TEXT,
                descricao     TEXT,
                tags          TEXT,
                pasta_fotos   TEXT,
                status        TEXT DEFAULT 'Pendente',
                data_postado  TEXT
            )
        """)

        # ── histórico de postagens (1 linha por postagem realizada) ──────
        # Armazena quais fotos foram usadas e a URL do anúncio publicado.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS postagens (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                produto_id    INTEGER NOT NULL,
                data_postagem TEXT NOT NULL,
                fotos_usadas  TEXT NOT NULL,   -- JSON: lista de nomes de arquivo
                url_anuncio   TEXT,            -- URL do anúncio no Facebook
                fb_listing_id TEXT,            -- ID interno do listing no FB (extraído da URL)
                status        TEXT DEFAULT 'Ativo',
                data_remocao  TEXT,
                ultima_renovacao TEXT,
                FOREIGN KEY(produto_id) REFERENCES produtos(id)
            )
        """)

        # ── métricas de desempenho ────────────────────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS metricas (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                postagem_id   INTEGER NOT NULL,
                data_coleta   TEXT NOT NULL,
                cliques       INTEGER DEFAULT 0,
                visualizacoes INTEGER DEFAULT 0,
                mensagens     INTEGER DEFAULT 0,
                FOREIGN KEY(postagem_id) REFERENCES postagens(id)
            )
        """)

        # ── configurações persistentes simples (chave/valor) ──────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS configuracoes (
                chave   TEXT PRIMARY KEY,
                valor   TEXT
            )
        """)

        # ── agendamentos de postagem automática ───────────────────────────
        conn.execute("""
            CREATE TABLE IF NOT EXISTS agendamentos (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                nome             TEXT NOT NULL,
                tipo             TEXT NOT NULL,       -- 'unico' | 'recorrente'
                data             TEXT,                -- 'AAAA-MM-DD' (só p/ 'unico')
                dias_semana      TEXT,                -- '0,2,4' Seg=0..Dom=6 (só p/ 'recorrente')
                hora             TEXT NOT NULL,        -- 'HH:MM'
                selecao          TEXT NOT NULL,        -- 'pendentes' | 'ids'
                produtos_ids     TEXT,                -- JSON: lista de ids (só p/ selecao='ids')
                limite_produtos  INTEGER,              -- máx. produtos por execução (NULL = sem limite)
                ativo            INTEGER DEFAULT 1,
                ultima_execucao  TEXT,
                criado_em        TEXT NOT NULL
            )
        """)

        conn.commit()

        # ── migração de colunas legadas ──────────────────────────────────
        cols_existentes = {row[1] for row in conn.execute("PRAGMA table_info(produtos)")}
        cols_esperadas = {
            "categoria":      "TEXT",
            "condicao":       "TEXT",
            "descricao":      "TEXT",
            "tags":           "TEXT",
            "pasta_fotos":    "TEXT",
            "status":         "TEXT DEFAULT 'Pendente'",
            "data_postado":   "TEXT",
            # Variações de título e descrição (JSON list of strings)
            "titulos_json":   "TEXT",
            "descricoes_json":"TEXT",
            "tags_json":      "TEXT",
        }
        for nome, tipo in cols_esperadas.items():
            if nome not in cols_existentes:
                conn.execute(f"ALTER TABLE produtos ADD COLUMN {nome} {tipo}")
        conn.execute("UPDATE produtos SET status='Pendente' WHERE status IS NULL")
        conn.commit()


# ── configurações persistentes (chave/valor) ─────────────────────────────────
def config_get(chave, padrao=""):
    with db_conn() as conn:
        row = conn.execute("SELECT valor FROM configuracoes WHERE chave=?", (chave,)).fetchone()
        return row[0] if row else padrao

def config_set(chave, valor):
    with db_conn() as conn:
        conn.execute(
            "INSERT INTO configuracoes (chave, valor) VALUES (?, ?) "
            "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
            (chave, str(valor))
        )
        conn.commit()

def config_incrementar(chave, delta=1):
    """Incrementa um contador persistente (ex.: total histórico de
    sucessos/falhas de postagem) — sobrevive a reinícios do programa,
    ao contrário de uma variável em memória."""
    atual = int(config_get(chave, "0") or 0)
    config_set(chave, atual + delta)
    return atual + delta


# ── Histórico de sucesso/falha ao selecionar categoria ───────────────────────
# Guarda, por categoria, quantas vezes a seleção automática deu certo/errado
# nesta conta ao longo do tempo. Serve pra avisar o usuário ANTES de postar
# ("essa categoria costuma falhar") em vez de só descobrir depois que o
# anúncio já foi ao ar sem categoria certa.
def _categoria_stat_chave(categoria, tipo):
    slug = re.sub(r'[^a-zA-Z0-9_]', '_', (categoria or '').strip().lower())[:40]
    return f"cat_{tipo}:{slug}"

def categoria_registrar_resultado(categoria, sucesso):
    if not categoria:
        return
    chave = _categoria_stat_chave(categoria, "sucesso" if sucesso else "falha")
    config_incrementar(chave, 1)

def categoria_tem_risco_falha(categoria, limite=2):
    """True se essa categoria já falhou 'limite' vezes ou mais nesta conta —
    sinal de que o texto cadastrado provavelmente não bate mais com o que o
    Facebook está mostrando, valendo a pena rodar o diagnóstico."""
    if not categoria:
        return False
    chave_falha = _categoria_stat_chave(categoria, "falha")
    return int(config_get(chave_falha, "0") or 0) >= limite


# ── Cache de categoria: memoriza qual texto o Facebook aceitou de fato ───────
# O Facebook troca o texto exato de categorias como "Celulares" com frequência
# (varia por conta de A/B test, idioma, região). O _MAPA_CATEGORIAS embutido
# no código é um bom ponto de partida, mas fica desatualizado. Assim que uma
# tentativa acerta, guardamos o texto que funcionou pra essa categoria — na
# próxima postagem ele é tentado PRIMEIRO, antes de percorrer a lista toda.
# Isso não substitui o mapa (continua servindo de fallback pra categorias
# nunca postadas ainda), só evita repetir tentativa-e-erro sempre.
def _categoria_cache_get_texto(categoria):
    """Retorna o texto de opção do Facebook que funcionou da última vez
    pra essa categoria, ou None se ainda não foi descoberto."""
    try:
        cache = json.loads(config_get("categoria_cache_textos", "{}") or "{}")
        return cache.get(categoria) or None
    except (json.JSONDecodeError, TypeError, AttributeError):
        return None


def _categoria_cache_salvar(categoria, texto):
    """Lembra qual texto de opção funcionou pra essa categoria no Facebook."""
    if not texto:
        return
    try:
        cache = json.loads(config_get("categoria_cache_textos", "{}") or "{}")
        if not isinstance(cache, dict):
            cache = {}
    except (json.JSONDecodeError, TypeError):
        cache = {}
    if cache.get(categoria) != texto:
        cache[categoria] = texto
        config_set("categoria_cache_textos", json.dumps(cache, ensure_ascii=False))


def db_dashboard_stats():
    """Agrega os números que alimentam o painel de Resumo: quantos
    produtos existem/estão pendentes, quantos anúncios estão ativos,
    quantos foram postados nos últimos 7 dias, as métricas totais dos
    anúncios ativos e a taxa de sucesso histórica de postagem (contador
    persistente, não conta tentativas em Modo Teste)."""
    with db_conn() as conn:
        total_produtos     = conn.execute("SELECT COUNT(*) FROM produtos").fetchone()[0]
        produtos_pendentes = conn.execute(
            "SELECT COUNT(*) FROM produtos WHERE status='Pendente'").fetchone()[0]
        anuncios_ativos    = conn.execute(
            "SELECT COUNT(*) FROM postagens WHERE status='Ativo'").fetchone()[0]
        datas_postagem = [r[0] for r in conn.execute("SELECT data_postagem FROM postagens")]

    limite_dt = datetime.now() - timedelta(days=7)
    postados_semana = 0
    for data_str in datas_postagem:
        try:
            if datetime.strptime(data_str, "%d/%m/%Y %H:%M") >= limite_dt:
                postados_semana += 1
        except Exception:
            pass

    cliques_total = visualizacoes_total = mensagens_total = 0
    for post in db_get_postagens_ativas():
        m = db_get_ultima_metrica(post['id'])
        if m:
            cliques_total       += m.get('cliques', 0) or 0
            visualizacoes_total += m.get('visualizacoes', 0) or 0
            mensagens_total     += m.get('mensagens', 0) or 0

    sucessos   = int(config_get("stat_sucessos", "0") or 0)
    falhas     = int(config_get("stat_falhas", "0") or 0)
    tentativas = sucessos + falhas
    taxa_sucesso = round((sucessos / tentativas) * 100) if tentativas > 0 else None

    return {
        "total_produtos":      total_produtos,
        "produtos_pendentes":  produtos_pendentes,
        "anuncios_ativos":     anuncios_ativos,
        "postados_semana":     postados_semana,
        "cliques_total":       cliques_total,
        "visualizacoes_total": visualizacoes_total,
        "mensagens_total":     mensagens_total,
        "sucessos":            sucessos,
        "falhas":              falhas,
        "tentativas":          tentativas,
        "taxa_sucesso":        taxa_sucesso,
    }


# ── CRUD agendamentos ────────────────────────────────────────────────────────
def db_agendamento_criar(dados):
    with db_conn() as conn:
        cur = conn.execute("""
            INSERT INTO agendamentos
                (nome, tipo, data, dias_semana, hora, selecao, produtos_ids,
                 limite_produtos, ativo, ultima_execucao, criado_em)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, NULL, ?)
        """, (
            dados["nome"], dados["tipo"], dados.get("data"), dados.get("dias_semana"),
            dados["hora"], dados["selecao"],
            json.dumps(dados.get("produtos_ids", [])) if dados.get("produtos_ids") else None,
            dados.get("limite_produtos"),
            datetime.now().strftime("%d/%m/%Y %H:%M"),
        ))
        conn.commit()
        return cur.lastrowid

def db_agendamento_atualizar(aid, dados):
    with db_conn() as conn:
        conn.execute("""
            UPDATE agendamentos SET
                nome=?, tipo=?, data=?, dias_semana=?, hora=?, selecao=?,
                produtos_ids=?, limite_produtos=?
            WHERE id=?
        """, (
            dados["nome"], dados["tipo"], dados.get("data"), dados.get("dias_semana"),
            dados["hora"], dados["selecao"],
            json.dumps(dados.get("produtos_ids", [])) if dados.get("produtos_ids") else None,
            dados.get("limite_produtos"), aid,
        ))
        conn.commit()

def db_agendamento_listar():
    with db_conn() as conn:
        rows = conn.execute("SELECT * FROM agendamentos ORDER BY hora ASC").fetchall()
        return [dict(r) for r in rows]

def db_agendamento_excluir(aid):
    with db_conn() as conn:
        conn.execute("DELETE FROM agendamentos WHERE id=?", (aid,))
        conn.commit()

def db_agendamento_toggle_ativo(aid):
    with db_conn() as conn:
        conn.execute("UPDATE agendamentos SET ativo = 1 - ativo WHERE id=?", (aid,))
        conn.commit()

def db_agendamento_marcar_executado(aid, quando):
    with db_conn() as conn:
        conn.execute("UPDATE agendamentos SET ultima_execucao=? WHERE id=?", (quando, aid))
        conn.commit()


def _normalizar_texto(txt):
    """Remove acentos, caixa alta, variações de travessão e espaços
    duplicados pra comparação — 'São Paulo' / 'sao paulo', ou
    'Usado - bom estado' / 'Usado – bom estado' (o Facebook às vezes usa
    um travessão diferente do que a gente digita) devem casar igual."""
    if not txt:
        return ""
    txt = unicodedata.normalize("NFKD", txt)
    txt = "".join(c for c in txt if not unicodedata.combining(c))
    txt = txt.replace("–", "-").replace("—", "-").replace("\xa0", " ")
    txt = re.sub(r"\s+", " ", txt)
    return txt.lower().strip()


def _parse_palavras_bloqueadas(texto_bruto):
    """Transforma o texto digitado pelo usuário (separado por vírgula e/ou
    quebra de linha) numa lista de palavras já normalizadas, sem vazias
    nem duplicadas."""
    if not texto_bruto:
        return []
    partes = re.split(r"[,\n]", texto_bruto)
    vistas, resultado = set(), []
    for p in partes:
        norm = _normalizar_texto(p)
        if norm and norm not in vistas:
            vistas.add(norm)
            resultado.append(norm)
    return resultado


# ── CRUD produtos ────────────────────────────────────────────────────────────
def db_get_all():
    with db_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM produtos ORDER BY id DESC")]

def db_get_by_id(pid):
    with db_conn() as conn:
        row = conn.execute("SELECT * FROM produtos WHERE id=?", (pid,)).fetchone()
        return dict(row) if row else None

def db_insert(dados):
    with db_conn() as conn:
        conn.execute("""
            INSERT INTO produtos (titulo, preco, categoria, condicao, descricao, tags, pasta_fotos,
                                  titulos_json, descricoes_json, tags_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (dados['titulo'], dados['preco'], dados['categoria'], dados['condicao'],
              dados['descricao'], dados['tags'], dados['pasta_fotos'],
              dados.get('titulos_json'), dados.get('descricoes_json'), dados.get('tags_json')))
        conn.commit()

def db_update(pid, dados):
    with db_conn() as conn:
        conn.execute("""
            UPDATE produtos SET titulo=?, preco=?, categoria=?, condicao=?,
                descricao=?, tags=?, pasta_fotos=?,
                titulos_json=?, descricoes_json=?, tags_json=? WHERE id=?
        """, (dados['titulo'], dados['preco'], dados['categoria'], dados['condicao'],
              dados['descricao'], dados['tags'], dados['pasta_fotos'],
              dados.get('titulos_json'), dados.get('descricoes_json'), dados.get('tags_json'),
              pid))
        conn.commit()

def db_delete(pid):
    with db_conn() as conn:
        conn.execute("DELETE FROM produtos WHERE id=?", (pid,))
        conn.commit()

def db_marcar_postado(pid):
    with db_conn() as conn:
        conn.execute("UPDATE produtos SET status=?, data_postado=? WHERE id=?",
                     ("Postado", datetime.now().strftime("%d/%m/%Y %H:%M"), pid))
        conn.commit()


# ── Cópia de produto entre contas ─────────────────────────────────────────────
def db_copiar_produto_para_conta(produto_id, caminho_db_destino, pasta_fotos_destino_base=None):
    """Copia um produto do banco ATIVO (conta atual) para o banco .db de
    OUTRA conta, sem depender de trocar a conta ativa do app.

    Por que não usar set_active_db()/db_setup() aqui: o app roda tarefas em
    segundo plano (agendador, coleta de métricas) que leem _active_db_path
    a qualquer momento. Trocar esse global temporariamente para copiar um
    produto arriscaria uma dessas threads gravar/ler no banco errado no
    meio da cópia. Por isso esta função abre uma conexão sqlite3 direta
    para o arquivo de destino, sem tocar no banco ativo.

    O produto chega na conta de destino como 'Pendente' (não copiamos
    status/data_postado nem histórico de postagens/fotos usadas — isso é
    intencional: postar em uma conta não deve fazer o produto já nascer
    "postado" na outra, e cada conta controla suas próprias fotos já
    utilizadas de forma independente, mesmo que aponte pra mesma pasta).

    Se `pasta_fotos_destino_base` for informado, as FOTOS também são
    copiadas fisicamente para dentro dessa pasta (uma subpasta por
    produto), e o produto na conta de destino aponta pra essa cópia nova.
    Isso evita o problema mais comum de suporte: copiar produto pra uma
    conta usada em outro computador (ou pasta reorganizada depois) e o
    produto "nascer" sem foto porque o caminho antigo não existe lá. Se
    a cópia física falhar por qualquer motivo, cai de volta pro
    comportamento antigo (aponta pro mesmo caminho de origem) em vez de
    travar a cópia do produto inteiro.

    Retorna (novo_id, fotos_copiadas, fotos_copiadas_fisicamente).
    """
    produto = db_get_by_id(produto_id)
    if not produto:
        raise ValueError("Produto não encontrado na conta atual.")

    pasta_origem = produto.get('pasta_fotos')
    pasta_fotos_final = pasta_origem
    fotos_copiadas_fisicamente = False
    n_fotos_copiadas = 0

    if pasta_fotos_destino_base and pasta_origem and os.path.isdir(pasta_origem):
        try:
            slug_titulo = re.sub(r'[^a-zA-Z0-9_]', '_', (produto.get('titulo') or 'produto')
                                  .strip().lower())[:30]
            nome_pasta_destino = f"produto_{produto_id}_{slug_titulo}".strip('_')
            destino_fotos = os.path.join(pasta_fotos_destino_base, nome_pasta_destino)
            os.makedirs(destino_fotos, exist_ok=True)
            for nome_arq in os.listdir(pasta_origem):
                if nome_arq.lower().endswith(EXTENSOES_IMG):
                    shutil.copy2(os.path.join(pasta_origem, nome_arq),
                                 os.path.join(destino_fotos, nome_arq))
                    n_fotos_copiadas += 1
            if n_fotos_copiadas:
                pasta_fotos_final = destino_fotos
                fotos_copiadas_fisicamente = True
        except Exception:
            # Cópia física falhou (permissão, disco cheio etc.) — não deixa
            # isso impedir a cópia dos DADOS do produto; só mantém o
            # caminho antigo, como se pasta_fotos_destino_base não tivesse
            # sido informado.
            pasta_fotos_final = pasta_origem
            fotos_copiadas_fisicamente = False
            n_fotos_copiadas = 0

    conn = sqlite3.connect(caminho_db_destino)
    try:
        # Garante que a tabela exista no destino (útil se essa conta ainda
        # não foi aberta pelo app nesta sessão) e migra colunas legadas,
        # espelhando o que db_setup() faz para a tabela 'produtos'.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS produtos (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                titulo        TEXT NOT NULL,
                preco         TEXT NOT NULL,
                categoria     TEXT,
                condicao      TEXT,
                descricao     TEXT,
                tags          TEXT,
                pasta_fotos   TEXT,
                status        TEXT DEFAULT 'Pendente',
                data_postado  TEXT
            )
        """)
        cols_existentes = {row[1] for row in conn.execute("PRAGMA table_info(produtos)")}
        for nome, tipo in {
            "titulos_json":    "TEXT",
            "descricoes_json": "TEXT",
            "tags_json":       "TEXT",
        }.items():
            if nome not in cols_existentes:
                conn.execute(f"ALTER TABLE produtos ADD COLUMN {nome} {tipo}")

        cur = conn.execute("""
            INSERT INTO produtos (titulo, preco, categoria, condicao, descricao, tags,
                                   pasta_fotos, titulos_json, descricoes_json, tags_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            produto['titulo'], produto['preco'], produto.get('categoria'), produto.get('condicao'),
            produto.get('descricao'), produto.get('tags'), pasta_fotos_final,
            produto.get('titulos_json'), produto.get('descricoes_json'), produto.get('tags_json'),
        ))
        novo_id = cur.lastrowid
        conn.commit()
        return novo_id, n_fotos_copiadas, fotos_copiadas_fisicamente
    finally:
        conn.close()


# ── CRUD postagens ────────────────────────────────────────────────────────────
def db_registrar_postagem(produto_id, fotos_usadas, url_anuncio="", fb_listing_id=""):
    """Salva o registro da postagem e retorna o id gerado.

    Nomes de arquivo são gravados em lowercase para garantir comparação
    case-insensitive consistente com db_get_fotos_ja_usadas.
    """
    fotos_json = json.dumps(
        [os.path.basename(f).lower() for f in fotos_usadas],
        ensure_ascii=False
    )
    agora      = datetime.now().strftime("%d/%m/%Y %H:%M")
    with db_conn() as conn:
        cur = conn.execute("""
            INSERT INTO postagens (produto_id, data_postagem, fotos_usadas, url_anuncio, fb_listing_id)
            VALUES (?, ?, ?, ?, ?)
        """, (produto_id, agora, fotos_json, url_anuncio, fb_listing_id))
        conn.commit()
        return cur.lastrowid

def db_get_postagens_ativas(produto_id=None):
    with db_conn() as conn:
        if produto_id:
            rows = conn.execute(
                "SELECT * FROM postagens WHERE produto_id=? AND status='Ativo' ORDER BY id DESC",
                (produto_id,)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT p.*, pr.titulo FROM postagens p "
                "JOIN produtos pr ON p.produto_id=pr.id "
                "WHERE p.status='Ativo' ORDER BY p.id DESC"
            ).fetchall()
        return [dict(r) for r in rows]

def db_get_todas_postagens():
    with db_conn() as conn:
        rows = conn.execute(
            "SELECT p.*, pr.titulo FROM postagens p "
            "JOIN produtos pr ON p.produto_id=pr.id "
            "ORDER BY p.id DESC"
        ).fetchall()
        return [dict(r) for r in rows]

def db_marcar_removido(postagem_id):
    with db_conn() as conn:
        row = conn.execute(
            "SELECT produto_id FROM postagens WHERE id=?", (postagem_id,)
        ).fetchone()
        conn.execute("UPDATE postagens SET status='Removido', data_remocao=? WHERE id=?",
                     (datetime.now().strftime("%d/%m/%Y %H:%M"), postagem_id))
        conn.commit()
        produto_id = row[0] if row else None

    # Se o produto não tiver mais NENHUMA postagem ativa, volta o status para
    # 'Pendente'. Isso corrige o caso em que o anúncio foi excluído (manual ou
    # automaticamente) mas a aba Produtos continuava mostrando 'Postado' —
    # o que sugeria, de forma equivocada, que o anúncio ainda estava no ar.
    # Um produto com outros anúncios ainda ativos permanece 'Postado'.
    if produto_id is not None:
        with db_conn() as conn:
            ainda_ativo = conn.execute(
                "SELECT COUNT(*) FROM postagens WHERE produto_id=? AND status='Ativo'",
                (produto_id,)
            ).fetchone()[0]
            if ainda_ativo == 0:
                conn.execute(
                    "UPDATE produtos SET status='Pendente' WHERE id=?",
                    (produto_id,)
                )
                conn.commit()

def db_marcar_renovado(postagem_id):
    with db_conn() as conn:
        agora = datetime.now().strftime("%d/%m/%Y %H:%M")
        conn.execute("UPDATE postagens SET ultima_renovacao=?, data_postagem=? WHERE id=?",
                     (agora, agora, postagem_id))
        conn.commit()

# ════════════════════════════════════════════════════════════════════════════
# VARIAÇÕES DE TÍTULO / DESCRIÇÃO / TAGS
# ════════════════════════════════════════════════════════════════════════════

def _parse_variacoes(json_str, fallback=""):
    """Desserializa uma lista JSON de variações.
    Retorna lista com pelo menos 1 item (o fallback) se o JSON for inválido.
    """
    if json_str:
        try:
            lst = json.loads(json_str)
            if isinstance(lst, list) and lst:
                return [str(v).strip() for v in lst if str(v).strip()]
        except (json.JSONDecodeError, TypeError):
            pass
    return [fallback] if fallback else [""]


def _escolher_variacao(variacoes, produto_id, campo):
    """Escolhe a variação usando round-robin baseado no número de postagens
    anteriores deste produto — garante rotação uniforme sem aleatoriedade pura.

    campo: string usada como salt para variar o índice por campo
    (título e descrição rotacionam de forma independente).
    """
    if len(variacoes) <= 1:
        return variacoes[0]
    with db_conn() as conn:
        n = conn.execute(
            "SELECT COUNT(*) FROM postagens WHERE produto_id=?",
            (produto_id,)
        ).fetchone()[0]
    # Salt por campo para que título e descrição não rotem em sincronia
    salt = sum(ord(c) for c in campo) % len(variacoes)
    idx  = (n + salt) % len(variacoes)
    return variacoes[idx]


def produto_get_variacao(p, campo_json, campo_legado, produto_id):
    """Retorna a variação a ser usada para um produto.

    Prioridade:
      1. Lista JSON (campo_json) — se tiver mais de 1 item, rotaciona
      2. Valor legado (campo_legado) — compatibilidade com registros antigos
    """
    variacoes = _parse_variacoes(p.get(campo_json), p.get(campo_legado, ""))
    return _escolher_variacao(variacoes, produto_id, campo_json)


def db_get_fotos_ja_usadas(produto_id):
    """Retorna conjunto de nomes de arquivo (lowercase) já usados em postagens ativas.

    Normaliza para minúsculas para evitar falsos negativos em sistemas
    case-insensitive (Windows): 'Foto1.JPG' e 'foto1.jpg' são tratados
    como o mesmo arquivo.

    Silencia erros de desserialização mas os loga no stderr para diagnóstico,
    em vez de descartá-los silenciosamente.
    """
    with db_conn() as conn:
        rows = conn.execute(
            "SELECT id, fotos_usadas FROM postagens WHERE produto_id=? AND status='Ativo'",
            (produto_id,)
        ).fetchall()
    usadas = set()
    for row in rows:
        valor = row[1]
        # Bug 4: valor pode ser None, string vazia ou JSON inválido
        if not valor:
            continue
        try:
            nomes = json.loads(valor)
            if isinstance(nomes, list):
                # Bug 2: normaliza para lowercase para comparação case-insensitive
                usadas.update(n.lower() for n in nomes if isinstance(n, str))
        except (json.JSONDecodeError, TypeError) as e:
            import sys
            print(f"[AVISO] fotos_usadas inválido na postagem id={row[0]}: {e}",
                  file=sys.stderr)
    return usadas

def db_resetar_fotos_usadas(produto_id):
    """Libera todas as fotos já usadas de um produto específico.

    Limpa o campo fotos_usadas das postagens ATIVAS desse produto,
    sem apagar as postagens em si (mantém o histórico/anúncio ativo).
    Retorna o número de postagens afetadas.
    """
    with db_conn() as conn:
        cur = conn.execute(
            "UPDATE postagens SET fotos_usadas='[]' WHERE produto_id=? AND status='Ativo'",
            (produto_id,)
        )
        conn.commit()
        return cur.rowcount


def db_resetar_fotos_usadas_geral():
    """Libera todas as fotos já usadas de TODOS os produtos.

    Limpa o campo fotos_usadas de todas as postagens ATIVAS do sistema.
    Retorna o número de postagens afetadas.
    """
    with db_conn() as conn:
        cur = conn.execute(
            "UPDATE postagens SET fotos_usadas='[]' WHERE status='Ativo'"
        )
        conn.commit()
        return cur.rowcount


def db_get_postagens_para_renovar():
    """Retorna postagens ativas com mais de 7 dias sem renovação.
    BUG CORRIGIDO: formato dd/mm/yyyy não ordena corretamente como string.
    Comparação agora é feita em Python com datetime real.
    """
    limite_dt = datetime.now() - timedelta(days=7)

    with db_conn() as conn:
        rows = conn.execute(
            "SELECT p.*, pr.titulo FROM postagens p "
            "JOIN produtos pr ON p.produto_id=pr.id "
            "WHERE p.status='Ativo'",
        ).fetchall()

    def _dt(val):
        if not val:
            return None
        for fmt in ("%d/%m/%Y %H:%M", "%Y-%m-%d %H:%M", "%d/%m/%Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(val, fmt)
            except ValueError:
                continue
        return None

    resultado = []
    for row in rows:
        d = dict(row)
        data_post  = _dt(d.get('data_postagem'))
        ultima_ren = _dt(d.get('ultima_renovacao'))
        if data_post and data_post < limite_dt:
            if ultima_ren is None or ultima_ren < limite_dt:
                resultado.append(d)
    return resultado


# ── CRUD métricas ─────────────────────────────────────────────────────────────
def db_salvar_metrica(postagem_id, cliques=0, visualizacoes=0, mensagens=0):
    agora = datetime.now().strftime("%d/%m/%Y %H:%M")
    with db_conn() as conn:
        conn.execute("""
            INSERT INTO metricas (postagem_id, data_coleta, cliques, visualizacoes, mensagens)
            VALUES (?, ?, ?, ?, ?)
        """, (postagem_id, agora, cliques, visualizacoes, mensagens))
        conn.commit()

def db_get_ultima_metrica(postagem_id):
    with db_conn() as conn:
        row = conn.execute(
            "SELECT * FROM metricas WHERE postagem_id=? ORDER BY id DESC LIMIT 1",
            (postagem_id,)
        ).fetchone()
        return dict(row) if row else None

def db_get_historico_metricas(postagem_id):
    with db_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM metricas WHERE postagem_id=? ORDER BY id DESC LIMIT 30",
            (postagem_id,)
        ).fetchall()
    return [dict(r) for r in rows]


# ════════════════════════════════════════════════════════════════════════════
class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Vendas Pro — Marketplace Bot v2")
        self.geometry("1190x860")
        self.minsize(1010, 760)
        self._aplicar_icone()

        self.running          = False
        self.dry_run          = False   # modo teste: preenche tudo mas não clica em Publicar
        self.product_rows     = []
        self.product_vars     = {}
        self._metrics_thread  = None
        self._metrics_stop    = threading.Event()
        # Lock global: garante que só UMA rotina por vez abre o navegador
        # com o perfil persistente. Duas rotinas abrindo o mesmo perfil
        # simultaneamente deixam a sessão instável para o Facebook, que
        # passa a tratar o login como "novo dispositivo" — é uma das
        # causas do pedido repetido de código de restauração de mensagens.
        self._browser_lock    = threading.Lock()
        self._log_file_lock   = threading.Lock()

        # ── Snapshot de configurações lidas por threads em background ────
        # CORREÇÃO: widgets/variáveis do Tkinter não são thread-safe. Antes,
        # funções chamadas dentro da thread de automação (human_type,
        # _abrir_browser_logado, postar_produto etc.) liam .get() direto
        # nas StringVar/BooleanVar da UI, o que pode causar instabilidade
        # intermitente. Agora, cada operação captura um snapshot simples
        # (dict) na thread principal ANTES de iniciar a thread de trabalho,
        # e o código de automação lê apenas desse dict.
        self._cfg = {
            "headless": False, "typing": True,
            "meetup": False, "retirada": False, "entrega": False,
            "limite_fotos": "10", "limite_grupos": "20", "grupos_auto": False,
            "grupos_bloqueados": [],
        }
        # Para o loop de background contínuo de métricas, que precisa
        # refletir mudanças de configuração feitas pelo usuário enquanto já
        # está rodando, mantemos um atributo simples atualizado via trace na
        # variável (escrita só na thread principal, leitura simples de
        # atributo Python é segura entre threads).
        self._live_intervalo_metricas_h = 24

        # ── Sistema de contas ────────────────────────────────────────────
        contas_setup()
        contas = contas_listar()
        if not contas:
            # Cria a conta padrão na primeira execução
            contas_inserir("Conta Principal")
            contas = contas_listar()

        self.contas       = contas
        self.conta_ativa  = contas[0]
        self._aplicar_conta(self.conta_ativa, init=True)

        self.configure(fg_color=BG_BASE)
        self.grid_columnconfigure(0, weight=3)
        self.grid_columnconfigure(1, weight=0)   # sidebar largura fixa
        self.grid_rowconfigure(1, weight=1)

        # ════════════════════════════════════════════════════════════════
        # TOPBAR — logo + conta
        # ════════════════════════════════════════════════════════════════
        topbar = ctk.CTkFrame(self, fg_color=BG_SIDEBAR, corner_radius=0, height=67)
        topbar.grid(row=0, column=0, columnspan=2, sticky="ew")
        topbar.grid_propagate(False)
        topbar.grid_columnconfigure(1, weight=1)
        topbar.grid_rowconfigure(0, weight=1)

        # Fita de destaque na cor da marca, colada na base da topbar — a
        # única "aresta viva" da janela, separa visualmente o app do resto
        # do sistema operacional sem depender de outra célula de grid.
        ctk.CTkFrame(topbar, fg_color=ACCENT, corner_radius=0, height=3
                     ).grid(row=1, column=0, columnspan=2, sticky="ew")

        # ── Logo / marca ──────────────────────────────────────────────────
        logo_frame = ctk.CTkFrame(topbar, fg_color="transparent")
        logo_frame.grid(row=0, column=0, padx=(22, 0), pady=10, sticky="w")

        monograma = ctk.CTkFrame(logo_frame, fg_color=ACCENT, corner_radius=10,
                                  width=38, height=38)
        monograma.pack(side="left")
        monograma.pack_propagate(False)
        ctk.CTkLabel(monograma, text="V", font=F(18, "bold"),
                     text_color=BG_BASE).pack(expand=True)

        marca_txt = ctk.CTkFrame(logo_frame, fg_color="transparent")
        marca_txt.pack(side="left", padx=(10, 0))
        ctk.CTkLabel(marca_txt, text="Vendas Pro",
                     font=F(17, "bold"), text_color=TXT_PRIMARY
                     ).pack(anchor="w")
        ctk.CTkLabel(marca_txt, text=f"Automação de Marketplace  •  v{APP_VERSION}",
                     font=F(10.5), text_color=TXT_MUTED
                     ).pack(anchor="w")
        link_att = ctk.CTkLabel(marca_txt, text="🔄  Verificar atualizações",
                                 font=F(9.5), text_color=ACCENT, cursor="hand2")
        link_att.pack(anchor="w", pady=(1, 0))
        link_att.bind("<Button-1>", lambda _e: self._checar_atualizacao(manual=True))
        self.link_att = link_att
        self._update_pendente = None  # guarda (versao, url, notas) enquanto não resolvido

        # ── Barra de conta ───────────────────────────────────────────────
        # Destaque visual: borda na cor de marca + ícone preenchido, pra
        # reduzir o erro comum de quem usa várias contas — cadastrar/postar
        # produto na conta errada sem perceber. Fica tudo em UMA linha só
        # (a topbar tem altura fixa; um rótulo extra empilhado em cima do
        # seletor de conta estourava essa altura e sobrepunha o conteúdo
        # abaixo — corrigido).
        conta_bar = ctk.CTkFrame(topbar, fg_color=BG_CARD, corner_radius=RADIUS_MD,
                                  border_width=2, border_color=ACCENT)
        conta_bar.grid(row=0, column=1, sticky="e", padx=22, pady=12)

        conta_icone = ctk.CTkFrame(conta_bar, fg_color=ACCENT, corner_radius=RADIUS_PILL,
                                    width=26, height=26)
        conta_icone.pack(side="left", padx=(8, 4), pady=6)
        conta_icone.pack_propagate(False)
        ctk.CTkLabel(conta_icone, text="👤", font=F(11)).pack(expand=True)

        nomes_contas = [c["nome"] for c in self.contas]
        self.var_conta = ctk.StringVar(value=self.conta_ativa["nome"])
        self.om_conta  = ctk.CTkOptionMenu(
            conta_bar, variable=self.var_conta, values=nomes_contas,
            width=170, height=30, fg_color=BG_INPUT,
            button_color=ACCENT, button_hover_color=ACCENT_HOVER,
            dropdown_fg_color=BG_CARD, corner_radius=RADIUS_SM,
            font=F(12, "bold"), command=self._on_trocar_conta
        )
        self.om_conta.pack(side="left", padx=2, pady=6)

        ctk.CTkFrame(conta_bar, fg_color=BORDER, width=1
                     ).pack(side="left", fill="y", padx=6, pady=8)

        def _icon_btn(parent, text, color, hover, cmd, tooltip=""):
            return ctk.CTkButton(parent, text=text, width=28, height=28,
                                 fg_color=color, hover_color=hover,
                                 corner_radius=RADIUS_SM, font=F(12),
                                 command=cmd)

        _icon_btn(conta_bar, "🧭", "transparent", BG_INPUT,
                  self._abrir_onboarding).pack(side="left", padx=1, pady=6)
        _icon_btn(conta_bar, "＋", "transparent", BG_INPUT,
                  self._dialog_nova_conta).pack(side="left", padx=1, pady=6)
        _icon_btn(conta_bar, "✎", "transparent", BG_INPUT,
                  self._dialog_renomear_conta).pack(side="left", padx=1, pady=6)
        _icon_btn(conta_bar, "✕", "transparent", RED,
                  self._dialog_excluir_conta).pack(side="left", padx=(1, 8), pady=6)

        # ════════════════════════════════════════════════════════════════
        # SIDEBAR (direita) — configurações + log + ações
        # ════════════════════════════════════════════════════════════════
        self.right_frame = ctk.CTkFrame(self, fg_color=BG_SIDEBAR,
                                         corner_radius=RADIUS_LG, width=330,
                                         border_width=1, border_color=BORDER_SOFT)
        self.right_frame.grid(row=1, column=1, sticky="nsew",
                               padx=(0, 16), pady=(12, 12))
        self.right_frame.grid_propagate(False)
        self.right_frame.grid_rowconfigure(3, weight=1, minsize=90)
        self.right_frame.grid_columnconfigure(0, weight=1)

        # ── Faixa de saúde do sistema ─────────────────────────────────────
        self._build_health_strip()

        self._build_config_panel()

        # ── Seção Log ────────────────────────────────────────────────────
        log_header = ctk.CTkFrame(self.right_frame, fg_color="transparent")
        log_header.grid(row=2, column=0, sticky="ew", padx=16, pady=(6, 4))
        ctk.CTkLabel(log_header, text="📝  Log de execução",
                     font=F(12, "bold"),
                     text_color=TXT_PRIMARY).pack(side="left")
        ctk.CTkButton(log_header, text="📁 pasta", width=54, height=20,
                      fg_color="transparent", hover_color=BG_CARD,
                      text_color=TXT_MUTED, font=F(10),
                      command=self._abrir_pasta_logs
                      ).pack(side="right", padx=(4, 0))
        ctk.CTkButton(log_header, text="📋 copiar", width=58, height=20,
                      fg_color="transparent", hover_color=BG_CARD,
                      text_color=TXT_MUTED, font=F(10),
                      command=self._copiar_log
                      ).pack(side="right", padx=(4, 0))
        ctk.CTkButton(log_header, text="limpar", width=50, height=20,
                      fg_color="transparent", hover_color=BG_CARD,
                      text_color=TXT_MUTED, font=F(10),
                      command=lambda: self.log_text.delete("1.0", "end")
                      ).pack(side="right")

        self.log_text = ctk.CTkTextbox(
            self.right_frame,
            font=F(10, family="Consolas"),
            fg_color=BG_BASE, text_color="#9fb0c3",
            corner_radius=RADIUS_MD, border_width=1, border_color=BORDER_SOFT
        )
        self.log_text.grid(row=3, column=0, sticky="nsew", padx=16, pady=(0, 12))

        # ── Botões de ação principais ────────────────────────────────────
        acoes = ctk.CTkFrame(self.right_frame, fg_color="transparent")
        acoes.grid(row=4, column=0, sticky="ew", padx=16, pady=(0, 16))
        acoes.grid_columnconfigure((0, 1), weight=1)

        # ── Barra de progresso da automação ────────────────────────────
        # Fica invisível (não ocupa espaço) até a automação começar. Dá pro
        # usuário leigo uma noção visual de "quanto falta" em vez de só
        # texto correndo no log, que é fácil de perder de vista.
        self.progresso_frame = ctk.CTkFrame(acoes, fg_color="transparent")
        self.lbl_progresso = ctk.CTkLabel(
            self.progresso_frame, text="", font=F(10.5, "bold"),
            text_color=TXT_PRIMARY, anchor="w")
        self.lbl_progresso.pack(fill="x", pady=(0, 4))
        self.barra_progresso = ctk.CTkProgressBar(
            self.progresso_frame, height=10, corner_radius=RADIUS_PILL,
            progress_color=ACCENT, fg_color=BG_INPUT)
        self.barra_progresso.pack(fill="x")
        self.barra_progresso.set(0)
        # Não dá .grid() ainda — só aparece quando a automação inicia.

        self.btn_start = ctk.CTkButton(
            acoes, text="🚀  Postar Selecionados",
            command=self.iniciar_automacao,
            fg_color=GREEN, hover_color=GREEN_HOVER,
            height=44, corner_radius=RADIUS_MD,
            font=F(12.5, "bold"),
            text_color=BG_BASE
        )
        self.btn_start.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 7))

        self.btn_stop = ctk.CTkButton(
            acoes, text="🛑  Parar",
            command=self.parar_automacao,
            fg_color=BG_CARD, hover_color=RED,
            height=34, corner_radius=RADIUS_MD,
            border_width=1, border_color=RED,
            text_color=RED, font=F(11, "bold")
        )
        self.btn_stop.grid(row=2, column=0, columnspan=2, sticky="ew")

        self.btn_login = ctk.CTkButton(
            acoes, text="🔑  Testar / renovar login",
            command=self.testar_login,
            fg_color="transparent", hover_color=BG_CARD,
            border_width=1, border_color=BORDER,
            height=30, corner_radius=RADIUS_MD,
            text_color=TXT_MUTED, font=F(10.5)
        )
        self.btn_login.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(6, 0))

        self.btn_diag_categorias = ctk.CTkButton(
            acoes, text="🔍  Diagnosticar categorias",
            command=self.diagnosticar_categorias,
            fg_color="transparent", hover_color=BG_CARD,
            border_width=1, border_color=BORDER,
            height=30, corner_radius=RADIUS_MD,
            text_color=TXT_MUTED, font=F(10.5)
        )
        self.btn_diag_categorias.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(6, 0))

        # ── Modo Teste ───────────────────────────────────────────────
        sep_teste = ctk.CTkFrame(acoes, fg_color=BORDER, height=1)
        sep_teste.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(12, 8))

        self.var_dry_run = ctk.BooleanVar(value=False)
        self.btn_dry_run = ctk.CTkCheckBox(
            acoes,
            text="🧪  Modo Teste (não publica)",
            variable=self.var_dry_run,
            command=self._toggle_dry_run,
            font=F(11),
            text_color=AMBER,
            fg_color=AMBER, hover_color="#d97706",
            checkmark_color=BG_BASE, border_color=AMBER,
        )
        self.btn_dry_run.grid(row=6, column=0, columnspan=2, sticky="w", pady=(0, 3))

        ctk.CTkLabel(
            acoes,
            text="Preenche tudo e para antes de publicar.\nSalva screenshot de cada etapa.",
            font=F(9),
            text_color=TXT_FAINT,
            justify="left",
        ).grid(row=7, column=0, columnspan=2, sticky="w")

        # ── Backup / exportação dos dados ────────────────────────────────
        sep_backup = ctk.CTkFrame(acoes, fg_color=BORDER, height=1)
        sep_backup.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(14, 8))

        ctk.CTkLabel(acoes, text="💾  Backup dos dados", font=F(10.5, "bold"),
                     text_color=TXT_FAINT
                     ).grid(row=9, column=0, columnspan=2, sticky="w", pady=(0, 6))

        ctk.CTkButton(
            acoes, text="⬇️  Exportar backup", command=self._exportar_backup,
            height=32, corner_radius=RADIUS_SM, fg_color=BG_INPUT, hover_color=BORDER,
            text_color=TXT_PRIMARY, font=F(10.5)
        ).grid(row=10, column=0, sticky="ew", padx=(0, 4))

        ctk.CTkButton(
            acoes, text="⬆️  Importar backup", command=self._importar_backup,
            height=32, corner_radius=RADIUS_SM, fg_color=BG_INPUT, hover_color=BORDER,
            text_color=TXT_PRIMARY, font=F(10.5)
        ).grid(row=10, column=1, sticky="ew", padx=(4, 0))

        ctk.CTkLabel(
            acoes,
            text="Guarda produtos, anúncios, métricas e agendamentos de "
                 "todas as contas num arquivo .zip. Se o computador "
                 "formatar, é só importar de novo.",
            font=F(9), text_color=TXT_FAINT, justify="left", wraplength=250,
        ).grid(row=11, column=0, columnspan=2, sticky="w", pady=(6, 0))

        self.captcha_event = threading.Event()

        # ════════════════════════════════════════════════════════════════
        # ÁREA PRINCIPAL (esquerda) — sidebar de navegação + conteúdo
        # ════════════════════════════════════════════════════════════════
        # CORREÇÃO/REDESIGN: antes a navegação era um CTkTabview (abas
        # horizontais espremidas dentro da própria área de conteúdo,
        # competindo visualmente com a topbar). Agora é um menu vertical
        # de verdade — mesma ideia de navegação de qualquer app moderno de
        # dashboard — com o item ativo destacado por uma barra jade e
        # badges de contagem pra dar leitura rápida sem precisar clicar.
        self.left_frame = ctk.CTkFrame(self, fg_color=BG_BASE, corner_radius=0)
        self.left_frame.grid(row=1, column=0, sticky="nsew", padx=(16, 8), pady=(12, 12))
        self.left_frame.grid_rowconfigure(0, weight=1)
        self.left_frame.grid_columnconfigure(0, weight=0)   # nav — largura fixa
        self.left_frame.grid_columnconfigure(1, weight=1)   # conteúdo — expande

        # ── Coluna de navegação ──────────────────────────────────────────
        nav_frame = ctk.CTkFrame(self.left_frame, fg_color=BG_CARD, width=176,
                                  corner_radius=RADIUS_LG, border_width=1,
                                  border_color=BORDER_SOFT)
        nav_frame.grid(row=0, column=0, sticky="ns", padx=(0, 8))
        nav_frame.grid_propagate(False)

        nav_itens = [
            ("resumo",    "🏠", "Resumo"),
            ("produtos",  "📦", "Produtos"),
            ("anuncios",  "📋", "Anúncios"),
            ("metricas",  "📊", "Métricas"),
            ("agenda",    "⏰", "Agendamentos"),
        ]
        self._nav_botoes = {}   # chave -> dict com os widgets do item, p/ atualizar estado/badge
        self._tela_atual = None
        nav_wrap = ctk.CTkFrame(nav_frame, fg_color="transparent")
        nav_wrap.pack(fill="x", padx=8, pady=(12, 6))
        for chave, icone, rotulo in nav_itens:
            self._criar_item_nav(nav_wrap, chave, icone, rotulo)

        # ── Coluna de conteúdo — um frame por tela, empilhados no mesmo
        # espaço; _navegar_para() decide qual fica visível ──────────────
        content_frame = ctk.CTkFrame(self.left_frame, fg_color=BG_CARD,
                                      corner_radius=RADIUS_LG, border_width=1,
                                      border_color=BORDER_SOFT)
        content_frame.grid(row=0, column=1, sticky="nsew")
        content_frame.grid_rowconfigure(0, weight=1)
        content_frame.grid_columnconfigure(0, weight=1)

        self.tab_resumo    = ctk.CTkFrame(content_frame, fg_color=BG_CARD, corner_radius=0)
        self.tab_produtos  = ctk.CTkFrame(content_frame, fg_color=BG_CARD, corner_radius=0)
        self.tab_anuncios  = ctk.CTkFrame(content_frame, fg_color=BG_CARD, corner_radius=0)
        self.tab_metricas  = ctk.CTkFrame(content_frame, fg_color=BG_CARD, corner_radius=0)
        self.tab_agenda    = ctk.CTkFrame(content_frame, fg_color=BG_CARD, corner_radius=0)

        self._telas = {
            "resumo":   self.tab_resumo,
            "produtos": self.tab_produtos,
            "anuncios": self.tab_anuncios,
            "metricas": self.tab_metricas,
            "agenda":   self.tab_agenda,
        }
        for tela in self._telas.values():
            tela.grid(row=0, column=0, sticky="nsew")

        self._build_tab_resumo()
        self._build_tab_produtos()
        self._build_tab_anuncios()
        self._build_tab_metricas()
        self._build_tab_agenda()

        self._navegar_para("resumo")

        # CORREÇÃO: estas chamadas dependem de widgets criados dentro dos
        # _build_tab_*() acima (ex.: renderizar_lista_produtos() usa
        # self.kpi_total, que só existe depois de _build_tab_produtos()) —
        # por isso rodam só agora, depois que todas as telas já existem.
        self.renderizar_lista_produtos()
        self._iniciar_coleta_metricas_background()
        self._iniciar_agendador_background()
        self._win_onboarding = None
        self.after(500, self._checar_onboarding)
        self.after(200, self._checar_saude_sistema)
        self.after(1500, self._checar_atualizacao)

        # Ctrl+F em qualquer tela pula direto pra busca de produtos —
        # evita o usuário ter que primeiro achar/clicar na aba certa.
        self.bind_all("<Control-f>", self._focar_busca_produtos)
        self.bind_all("<Control-F>", self._focar_busca_produtos)

    def _criar_item_nav(self, parent, chave, icone, rotulo):
        """Monta um item clicável do menu lateral: ícone + rótulo + badge de
        contagem opcional, com destaque visual (barra jade + fundo elevado)
        quando é a tela ativa."""
        item = ctk.CTkFrame(parent, fg_color="transparent", corner_radius=RADIUS_SM,
                             height=36)
        item.pack(fill="x", pady=2)
        item.pack_propagate(False)

        barra = ctk.CTkFrame(item, fg_color="transparent", width=3, corner_radius=0)
        barra.pack(side="left", fill="y")

        corpo = ctk.CTkFrame(item, fg_color="transparent")
        corpo.pack(side="left", fill="both", expand=True, padx=(6, 4))

        lbl = ctk.CTkLabel(corpo, text=f"{icone}  {rotulo}", font=F(11.5, "bold"),
                            text_color=TXT_MUTED, anchor="w")
        lbl.pack(side="left", pady=6)

        badge = ctk.CTkLabel(corpo, text="", font=F(9, "bold"),
                              text_color=ACCENT, width=0)
        badge.pack(side="right", pady=6)

        widgets = {"item": item, "barra": barra, "corpo": corpo, "label": lbl, "badge": badge}
        self._nav_botoes[chave] = widgets

        def _on_enter(_e, c=chave):
            if self._tela_atual != c:
                widgets["item"].configure(fg_color=BG_INPUT)

        def _on_leave(_e, c=chave):
            if self._tela_atual != c:
                widgets["item"].configure(fg_color="transparent")

        def _on_click(_e, c=chave):
            self._navegar_para(c)

        # CORREÇÃO: um CTkFrame/CTkLabel é só um contêiner por fora — o
        # clique/hover de mouse de verdade é recebido pelo widget Tkinter
        # interno (Canvas/Label) que ele desenha por dentro, não pelo
        # objeto CTk em si. Sem vincular também nesses filhos internos, o
        # bind no CTkLabel nunca disparava e o menu parecia "morto" ao
        # clicar no texto/ícone. Aplica o bind recursivamente em toda a
        # árvore de widgets do item pra garantir que qualquer ponto
        # clicável do item responda.
        def _bind_recursivo(widget):
            widget.bind("<Button-1>", _on_click, add="+")
            widget.bind("<Enter>", _on_enter, add="+")
            widget.bind("<Leave>", _on_leave, add="+")
            try:
                widget.configure(cursor="hand2")
            except Exception:
                pass
            for filho in widget.winfo_children():
                _bind_recursivo(filho)

        _bind_recursivo(item)

        return widgets

    def _navegar_para(self, chave):
        """Mostra a tela `chave` e esconde as demais, atualizando o
        destaque visual do item correspondente no menu lateral."""
        if chave not in self._telas:
            return
        self._telas[chave].tkraise()
        self._tela_atual = chave

        for k, w in self._nav_botoes.items():
            ativo = (k == chave)
            w["item"].configure(fg_color=BG_CARD_HOVER if ativo else "transparent")
            w["barra"].configure(fg_color=ACCENT if ativo else "transparent")
            w["label"].configure(text_color=TXT_PRIMARY if ativo else TXT_MUTED)

    def _atualizar_badges_nav(self, produtos_pendentes=None, anuncios_ativos=None):
        """Atualiza os contadores exibidos nos itens do menu lateral. Chamado
        junto com atualizar_resumo() pra não precisar de outra consulta ao
        banco — reaproveita os números que o Resumo já calculou."""
        if not hasattr(self, "_nav_botoes"):
            return
        if produtos_pendentes is not None:
            b = self._nav_botoes["produtos"]["badge"]
            b.configure(text=str(produtos_pendentes) if produtos_pendentes else "")
        if anuncios_ativos is not None:
            b = self._nav_botoes["anuncios"]["badge"]
            b.configure(text=str(anuncios_ativos) if anuncios_ativos else "")


    def _aplicar_icone(self):
        """Aplica o ícone da marca na janela e na barra de tarefas.
        Silencioso se o arquivo não existir (ex.: pasta assets/ não
        distribuída junto do executável) — nunca deve travar o app.
        """
        try:
            ico_path = os.path.join(BASE_DIR, "assets", "icone.ico")
            png_path = os.path.join(BASE_DIR, "assets", "icone.png")
            if os.path.exists(ico_path):
                self.iconbitmap(ico_path)
            if os.path.exists(png_path):
                from tkinter import PhotoImage
                self._icone_img = PhotoImage(file=png_path)  # mantém referência viva
                self.iconphoto(True, self._icone_img)
        except Exception:
            pass

    # ════════════════════════════════════════════════════════════════════
    # CONSTRUÇÃO DAS ABAS
    # ════════════════════════════════════════════════════════════════════
    def _tab_toolbar(self, tab, title, buttons, subtitle=None):
        """Cria uma toolbar padronizada no topo de cada aba.
        buttons: lista de (texto, cor, hover, comando, largura)
        """
        bar = elevated_card(tab, fg_color=BG_HEADER, height=48 if not subtitle else 58)
        bar.pack(fill="x", padx=8, pady=(8, 4))
        bar.pack_propagate(False)

        titulos = ctk.CTkFrame(bar, fg_color="transparent")
        titulos.pack(side="left", padx=16)
        ctk.CTkLabel(titulos, text=title, font=F(13.5, "bold"),
                     text_color=TXT_PRIMARY).pack(anchor="w")
        if subtitle:
            ctk.CTkLabel(titulos, text=subtitle, font=F(10.5),
                         text_color=TXT_MUTED).pack(anchor="w")

        # Botões da direita para a esquerda
        for txt, cor, hover, cmd, w in reversed(buttons):
            ctk.CTkButton(
                bar, text=txt, command=cmd,
                width=w, height=30, corner_radius=RADIUS_SM,
                fg_color=cor, hover_color=hover,
                font=F(11, "bold"), text_color="white"
            ).pack(side="right", padx=(0, 6), pady=9)
        return bar

    def _build_tab_resumo(self):
        tab = self.tab_resumo
        tab.configure(fg_color=BG_CARD)

        self._tab_toolbar(tab, "Resumo geral",
            [("⟳  Atualizar", BG_INPUT, BORDER, self.atualizar_resumo, 110)],
            subtitle="O que a ferramenta fez por você — visão de todas as abas, num só lugar"
        )

        scroll = ctk.CTkScrollableFrame(
            tab, fg_color="transparent",
            scrollbar_button_color=BORDER,
            scrollbar_button_hover_color=ACCENT
        )
        scroll.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        # ── Linha 1: catálogo e postagem ─────────────────────────────────
        linha1 = ctk.CTkFrame(scroll, fg_color="transparent")
        linha1.pack(fill="x", pady=(0, 8))
        for i in range(4):
            linha1.grid_columnconfigure(i, weight=1, uniform="resumo1")
        self.resumo_produtos_ativos = stat_card(linha1, "📦", "Produtos cadastrados", "0", ACCENT)
        self.resumo_anuncios_ativos = stat_card(linha1, "📋", "Anúncios no ar", "0", GREEN)
        self.resumo_postados_semana = stat_card(linha1, "🗓", "Postados essa semana", "0", GOLD)
        self.resumo_taxa_sucesso    = stat_card(linha1, "🎯", "Taxa de sucesso", "—", ACCENT)
        for i, card in enumerate((self.resumo_produtos_ativos, self.resumo_anuncios_ativos,
                                   self.resumo_postados_semana, self.resumo_taxa_sucesso)):
            card.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 5, 0))

        # ── Linha 2: alcance (métricas somadas dos anúncios ativos) ───────
        linha2 = ctk.CTkFrame(scroll, fg_color="transparent")
        linha2.pack(fill="x", pady=(0, 8))
        for i in range(3):
            linha2.grid_columnconfigure(i, weight=1, uniform="resumo2")
        self.resumo_cliques   = stat_card(linha2, "👆", "Cliques (total)", "0", PURPLE)
        self.resumo_views     = stat_card(linha2, "👁", "Visualizações (total)", "0", PURPLE)
        self.resumo_mensagens = stat_card(linha2, "💬", "Mensagens (total)", "0", PURPLE)
        for i, card in enumerate((self.resumo_cliques, self.resumo_views, self.resumo_mensagens)):
            card.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 5, 0))

        # ── Card de contexto: conta ativa + taxa de sucesso detalhada ────
        detalhe = elevated_card(scroll, fg_color=BG_HEADER)
        detalhe.pack(fill="x", pady=(4, 0))
        inner = ctk.CTkFrame(detalhe, fg_color="transparent")
        inner.pack(fill="x", padx=16, pady=14)
        ctk.CTkLabel(inner, text="📊  Sobre esses números", font=F(12, "bold"),
                     text_color=TXT_PRIMARY).pack(anchor="w")
        self.resumo_detalhe_lbl = ctk.CTkLabel(
            inner, text="Calculando...", font=F(10.5), text_color=TXT_MUTED,
            justify="left", wraplength=560)
        self.resumo_detalhe_lbl.pack(anchor="w", pady=(6, 0))

        self.atualizar_resumo()
        self._tick_atualizar_resumo()

    def _tick_atualizar_resumo(self):
        """Mantém o painel de Resumo fresco sozinho, sem depender de cada
        ação da automação lembrar de chamar atualizar_resumo() — atualiza
        a cada 20s enquanto o app estiver aberto (consulta é bem leve)."""
        self.atualizar_resumo()
        self.after(20000, self._tick_atualizar_resumo)

    def atualizar_resumo(self):
        try:
            s = db_dashboard_stats()
        except Exception:
            return

        self.resumo_produtos_ativos.value_label.configure(text=str(s["total_produtos"]))
        self.resumo_anuncios_ativos.value_label.configure(text=str(s["anuncios_ativos"]))
        self.resumo_postados_semana.value_label.configure(text=str(s["postados_semana"]))
        self.resumo_cliques.value_label.configure(text=str(s["cliques_total"]))
        self.resumo_views.value_label.configure(text=str(s["visualizacoes_total"]))
        self.resumo_mensagens.value_label.configure(text=str(s["mensagens_total"]))

        if s["taxa_sucesso"] is None:
            self.resumo_taxa_sucesso.value_label.configure(text="—", text_color=TXT_MUTED)
        else:
            cor = GREEN if s["taxa_sucesso"] >= 80 else (AMBER if s["taxa_sucesso"] >= 50 else RED)
            self.resumo_taxa_sucesso.value_label.configure(text=f"{s['taxa_sucesso']}%", text_color=cor)

        nome_conta = self.conta_ativa["nome"] if getattr(self, "conta_ativa", None) else ""
        if s["tentativas"] > 0:
            texto_taxa = (f"De {s['tentativas']} postagem(ns) real(is) tentada(s) nesta conta, "
                          f"{s['sucessos']} deram certo e {s['falhas']} falharam — "
                          f"essa é a taxa de sucesso acima (não conta o Modo Teste).")
        else:
            texto_taxa = ("Ainda não há postagens reais suficientes nesta conta pra calcular "
                          "uma taxa de sucesso — ela aparece aqui assim que o bot publicar "
                          "o primeiro anúncio de verdade (fora do Modo Teste).")
        self.resumo_detalhe_lbl.configure(
            text=f"Conta: {nome_conta}  •  {s['produtos_pendentes']} produto(s) ainda pendente(s) de "
                 f"postar.\n{texto_taxa}"
        )

        self._atualizar_badges_nav(
            produtos_pendentes=s["produtos_pendentes"],
            anuncios_ativos=s["anuncios_ativos"],
        )

    def _build_tab_produtos(self):
        tab = self.tab_produtos
        tab.configure(fg_color=BG_CARD)

        self._tab_toolbar(tab, "Produtos cadastrados",
            [
                ("➕  Novo Produto", GREEN, GREEN_HOVER, self.abrir_form_produto, 140),
                ("♻️  Resetar Fotos (Geral)", BG_INPUT, BORDER, self.resetar_fotos_usadas_geral, 190),
            ],
            subtitle="Seu catálogo — marque quem entra na próxima rodada de postagens"
        )

        # ── Painel de indicadores (KPIs) ─────────────────────────────────
        self.kpi_row = ctk.CTkFrame(tab, fg_color="transparent")
        self.kpi_row.pack(fill="x", padx=8, pady=(0, 8))
        for i in range(4):
            self.kpi_row.grid_columnconfigure(i, weight=1, uniform="kpi")
        self.kpi_total     = stat_card(self.kpi_row, "📦", "Produtos", "0", ACCENT)
        self.kpi_pendentes = stat_card(self.kpi_row, "🕓", "Pendentes", "0", AMBER)
        self.kpi_postados  = stat_card(self.kpi_row, "✅", "Postados", "0", GREEN)
        self.kpi_selecionados = stat_card(self.kpi_row, "☑️", "Selecionados p/ postar", "0", GOLD)
        for i, card in enumerate((self.kpi_total, self.kpi_pendentes,
                                   self.kpi_postados, self.kpi_selecionados)):
            card.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 5, 0))

        # Barra de seleção rápida
        sel_row = ctk.CTkFrame(tab, fg_color="transparent")
        sel_row.pack(fill="x", padx=8, pady=(0, 6))
        for txt, cmd in [("☑️  Selecionar tudo", self.selecionar_tudo),
                          ("⬜  Desmarcar tudo",  self.desmarcar_tudo)]:
            ctk.CTkButton(sel_row, text=txt, command=cmd,
                          width=132, height=26, corner_radius=RADIUS_SM,
                          fg_color=BG_INPUT, hover_color=BORDER,
                          font=F(10.5), text_color=TXT_MUTED
                          ).pack(side="left", padx=(0, 6))

        # ── Busca de produto (Ctrl+F) ────────────────────────────────────
        # Cadastro grande vira uma lista longa de rolar — busca rápida por
        # título ou categoria evita o usuário ter que procurar visualmente
        # item por item. Ctrl+F em qualquer tela do app pula direto pra cá.
        self.var_busca_produtos = ctk.StringVar()
        self.entry_busca_produtos = ctk.CTkEntry(
            sel_row, textvariable=self.var_busca_produtos,
            placeholder_text="🔍  Buscar por título ou categoria... (Ctrl+F)",
            width=260, height=26, corner_radius=RADIUS_SM,
            fg_color=BG_INPUT, border_color=BORDER, font=F(10.5))
        self.entry_busca_produtos.pack(side="left", padx=(4, 0))
        self._busca_produtos_after_id = None

        def _on_busca_change(*_a):
            # Pequeno atraso (debounce) pra não re-renderizar a lista
            # inteira a cada tecla digitada em catálogos grandes.
            if self._busca_produtos_after_id:
                self.after_cancel(self._busca_produtos_after_id)
            self._busca_produtos_after_id = self.after(250, self.renderizar_lista_produtos)
        self.var_busca_produtos.trace_add("write", _on_busca_change)

        ctk.CTkButton(sel_row, text="✕", width=26, height=26, corner_radius=RADIUS_SM,
                      fg_color="transparent", hover_color=BORDER, text_color=TXT_MUTED,
                      font=F(11), command=lambda: self.var_busca_produtos.set("")
                      ).pack(side="left", padx=(2, 0))

        self.scroll_produtos = ctk.CTkScrollableFrame(
            tab, fg_color="transparent",
            scrollbar_button_color=BORDER,
            scrollbar_button_hover_color=ACCENT
        )
        self.scroll_produtos.pack(fill="both", expand=True, padx=8, pady=(0, 8))

    def _build_tab_anuncios(self):
        tab = self.tab_anuncios
        tab.configure(fg_color=BG_CARD)

        self._tab_toolbar(tab, "Anúncios publicados",
            [
                ("🔄  Verificar",        BG_INPUT,  BORDER,       self.iniciar_verificacao_anuncios, 110),
                ("⏫  Renovar Elegíveis", ACCENT,    ACCENT_HOVER, self.iniciar_renovacao_todos,       150),
            ],
            subtitle="O que já está no ar — acompanhe status e renove antes que caiam no fundo do feed"
        )

        self.scroll_anuncios = ctk.CTkScrollableFrame(
            tab, fg_color="transparent",
            scrollbar_button_color=BORDER,
            scrollbar_button_hover_color=ACCENT
        )
        self.scroll_anuncios.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.anuncio_rows = []

    def _build_tab_metricas(self):
        tab = self.tab_metricas
        tab.configure(fg_color=BG_CARD)

        self._tab_toolbar(tab, "Desempenho dos anúncios",
            [
                ("🔄  Coletar Agora", PURPLE, "#7c6ae8", self.iniciar_coleta_metricas_manual, 140),
            ],
            subtitle="Cliques, visualizações e mensagens de cada anúncio ativo"
        )

        # Intervalo de coleta automática
        int_frame = ctk.CTkFrame(tab, fg_color="transparent")
        int_frame.pack(fill="x", padx=12, pady=(0, 8))
        ctk.CTkLabel(int_frame, text="⏱  Coleta automática a cada",
                     font=F(11), text_color=TXT_MUTED).pack(side="left")
        self.var_intervalo_metricas = ctk.StringVar(value="24")
        ctk.CTkOptionMenu(
            int_frame, variable=self.var_intervalo_metricas,
            values=["12", "24", "36", "48"], width=64, height=26,
            corner_radius=RADIUS_SM,
            fg_color=BG_INPUT, button_color=PURPLE,
            button_hover_color="#7c6ae8",
            dropdown_fg_color=BG_CARD, font=F(11),
        ).pack(side="left", padx=6)
        # CORREÇÃO: o loop de coleta automática de métricas roda numa thread
        # em background e antes lia self.var_intervalo_metricas.get() direto
        # (não é thread-safe). Agora a escrita nessa StringVar (sempre na
        # thread principal) atualiza um atributo Python simples, que é
        # seguro de ler de outra thread.
        def _on_intervalo_metricas_change(*_a):
            try:
                self._live_intervalo_metricas_h = int(self.var_intervalo_metricas.get())
            except Exception:
                pass
        self.var_intervalo_metricas.trace_add("write", _on_intervalo_metricas_change)
        ctk.CTkLabel(int_frame, text="horas",
                     font=ctk.CTkFont(size=11), text_color=TXT_MUTED).pack(side="left")

        self.scroll_metricas = ctk.CTkScrollableFrame(
            tab, fg_color="transparent",
            scrollbar_button_color=BORDER,
            scrollbar_button_hover_color=PURPLE
        )
        self.scroll_metricas.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.metrica_rows = []

    def _build_tab_agenda(self):
        tab = self.tab_agenda
        tab.configure(fg_color=BG_CARD)

        self._tab_toolbar(tab, "Agendamentos",
            [
                ("➕  Novo Agendamento", GREEN, GREEN_HOVER, lambda: self.abrir_form_agendamento(), 170),
            ],
            subtitle="Postagens automáticas em dia e horário programados"
        )

        self.scroll_agenda = ctk.CTkScrollableFrame(
            tab, fg_color="transparent",
            scrollbar_button_color=BORDER,
            scrollbar_button_hover_color=ACCENT
        )
        self.scroll_agenda.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.agenda_rows = []
        self.renderizar_lista_agenda()

    def _build_health_strip(self):
        """Faixa fina no topo da barra lateral com o status dos 3 pontos
        que mais causam 'não funcionou e eu nem sei por quê': internet,
        Chromium instalado certo, e sessão do Facebook salva. Roda sozinha
        ao abrir o app e pode ser atualizada a qualquer momento no ⟳."""
        strip = ctk.CTkFrame(self.right_frame, fg_color=BG_HEADER,
                              corner_radius=RADIUS_MD)
        strip.grid(row=0, column=0, sticky="ew", padx=14, pady=(14, 0))
        self._health_strip = strip

        topo = ctk.CTkFrame(strip, fg_color="transparent")
        topo.pack(fill="x", padx=10, pady=(8, 2))
        ctk.CTkLabel(topo, text="🩺  Status do sistema", font=F(10.5, "bold"),
                     text_color=TXT_FAINT).pack(side="left")
        ctk.CTkButton(topo, text="⟳", width=20, height=18, corner_radius=RADIUS_SM,
                      fg_color="transparent", hover_color=BG_CARD, text_color=TXT_MUTED,
                      font=F(11), command=self._checar_saude_sistema
                      ).pack(side="right")

        linhas = ctk.CTkFrame(strip, fg_color="transparent")
        linhas.pack(fill="x", padx=10, pady=(2, 9))
        self._health_labels = {}
        for chave, texto in (("internet", "Internet"),
                              ("chromium", "Chromium"),
                              ("sessao",   "Sessão Facebook")):
            linha = ctk.CTkFrame(linhas, fg_color="transparent")
            linha.pack(fill="x", pady=1)
            ctk.CTkLabel(linha, text="⏳", font=F(10), width=16
                         ).pack(side="left")
            ctk.CTkLabel(linha, text=texto, font=F(10.5), text_color=TXT_MUTED
                         ).pack(side="left", padx=(2, 0))
            lbl_status = ctk.CTkLabel(linha, text="verificando...", font=F(10),
                                       text_color=TXT_FAINT)
            lbl_status.pack(side="right")
            self._health_labels[chave] = (linha.winfo_children()[0], lbl_status)

        # Botão de ação, escondido por padrão — aparece quando a sessão do
        # Facebook não está OK, pra dar um caminho direto de resolver em vez
        # de só mostrar um status vermelho/amarelo sem dizer o que fazer.
        self._btn_health_login = ctk.CTkButton(
            strip, text="🌐  Entrar no Facebook agora", height=26,
            corner_radius=RADIUS_SM, fg_color=AMBER, hover_color="#d97706",
            text_color=BG_BASE, font=F(10.5, "bold"),
            command=self.testar_login)
        # não empacota ainda — só quando necessário (ver _health_set)

    def _health_set(self, chave, ok, texto, aviso=False):
        """Atualiza o ícone/texto de uma linha da faixa de saúde.
        ok=True -> ✅, ok=False e aviso=True -> ⚠️, ok=False -> ❌."""
        icone_lbl, status_lbl = self._health_labels[chave]
        if ok:
            icone, cor = "✅", GREEN
        elif aviso:
            icone, cor = "⚠️", AMBER
        else:
            icone, cor = "❌", RED
        icone_lbl.configure(text=icone)
        status_lbl.configure(text=texto, text_color=cor)

        # Mostra/esconde o botão "Entrar no Facebook agora" junto da linha
        # de sessão — é o ponto onde o usuário leigo mais fica sem saber
        # qual é o próximo passo quando o status não está verde.
        if chave == "sessao":
            btn = self._btn_health_login
            if ok:
                btn.pack_forget()
            else:
                btn.pack(fill="x", padx=10, pady=(0, 9))

    def _checar_saude_sistema(self):
        """Dispara a checagem de saúde numa thread separada — nenhuma
        dessas 3 verificações deve travar a interface enquanto roda."""
        for chave in ("internet", "chromium", "sessao"):
            icone_lbl, status_lbl = self._health_labels[chave]
            icone_lbl.configure(text="⏳")
            status_lbl.configure(text="verificando...", text_color=TXT_FAINT)
        threading.Thread(target=self._checar_saude_thread, daemon=True).start()

    def _chromium_instalado(self):
        """Só verifica, sem tentar instalar. Retorna True/False."""
        try:
            with PLAYWRIGHT_LOCK, sync_playwright() as p:
                caminho = p.chromium.executable_path
            return bool(caminho) and os.path.exists(caminho)
        except Exception:
            return False

    def _checar_ou_instalar_chromium(self):
        """Verifica se o Chromium do Playwright existe nesta máquina; se não
        existir, tenta instalar automaticamente (equivalente a rodar
        'playwright install chromium' no terminal) antes de desistir.

        Isso resolve o caso mais comum de 'funciona no meu PC mas trava no
        de outra pessoa': em máquinas onde o Playwright nunca baixou o
        navegador (instalação nova, pasta de cache limpa, antivírus que
        removeu o binário etc.), a automação simplesmente não tinha como
        abrir o navegador — e o programa só avisava, sem se corrigir.
        """
        if self._chromium_instalado():
            return True, "Instalado"

        self.log("⏳ Chromium do Playwright não encontrado nesta máquina. "
                  "Baixando automaticamente (só acontece uma vez, pode levar "
                  "alguns minutos dependendo da internet)...")
        try:
            resultado = subprocess.run(
                [sys.executable, "-m", "playwright", "install", "chromium"],
                capture_output=True, text=True, timeout=600,
            )
        except subprocess.TimeoutExpired:
            self.log("❌ A instalação automática do Chromium demorou demais "
                      "(mais de 10 min) e foi cancelada. Verifique sua "
                      "internet e tente novamente, ou rode manualmente: "
                      "python -m playwright install chromium")
            return False, "Falha na instalação (tempo esgotado)"
        except Exception as e:
            self.log(f"❌ Não foi possível instalar o Chromium automaticamente: {e}\n"
                      "Rode manualmente no terminal: python -m playwright install chromium")
            return False, "Falha na instalação"

        if resultado.returncode != 0:
            trecho_erro = (resultado.stderr or resultado.stdout or "").strip()[-500:]
            self.log("❌ A instalação automática do Chromium falhou. "
                      f"Detalhe técnico: {trecho_erro}\n"
                      "Tente rodar manualmente: python -m playwright install chromium")
            return False, "Falha na instalação"

        # DIAGNÓSTICO: loga a saída real mesmo quando o subprocess retorna
        # sucesso (returncode 0). Isso ajuda a identificar o caso em que o
        # 'playwright install' roda rápido demais achando que já está tudo
        # instalado (revisão antiga em cache) mas o pacote playwright atual
        # espera uma revisão diferente do Chromium.
        saida = (resultado.stdout or "").strip()
        if saida:
            self.log(f"ℹ️ Saída do 'playwright install chromium':\n{saida[-800:]}")
        try:
            with PLAYWRIGHT_LOCK, sync_playwright() as p:
                self.log(f"ℹ️ Caminho esperado do Chromium: {p.chromium.executable_path}")
        except Exception as e:
            self.log(f"ℹ️ Não consegui determinar o caminho esperado do Chromium: {e}")

        # Confere de novo depois de instalar, pra garantir que pegou mesmo.
        if self._chromium_instalado():
            self.log("✅ Chromium instalado com sucesso. Já pode usar o bot normalmente.")
            return True, "Instalado agora"
        else:
            self.log("❌ A instalação rodou mas o Chromium ainda não foi encontrado. "
                      "Tente reiniciar o programa; se persistir, rode manualmente: "
                      "python -m playwright install chromium")
            return False, "Não encontrado após instalação"

    def _checar_saude_thread(self):
        # ── 1. Internet ──────────────────────────────────────────────────
        try:
            socket.create_connection(("www.facebook.com", 443), timeout=6)
            internet_ok, internet_msg = True, "Conectado"
        except Exception:
            internet_ok, internet_msg = False, "Sem conexão"
        self.after(0, lambda: self._health_set("internet", internet_ok, internet_msg))

        # ── 2. Chromium do Playwright instalado ────────────────────────────
        # CORREÇÃO: antes, se o Chromium não existisse (ex: primeira vez
        # rodando em um PC novo, ou instalação incompleta), o programa só
        # avisava "Não encontrado" e pedia pro usuário rodar um comando no
        # terminal manualmente — na prática isso travava o bot pra quem não
        # sabe usar linha de comando. Agora, se não encontrar o Chromium,
        # tentamos instalar automaticamente em background antes de desistir.
        chromium_ok, chromium_msg = self._checar_ou_instalar_chromium()
        self.after(0, lambda: self._health_set("chromium", chromium_ok, chromium_msg))

        # ── 3. Sessão do Facebook salva (heurística leve, sem abrir navegador) ──
        # Verificação real (com garantia) exigiria abrir um navegador a cada
        # abertura do app, o que é lento e intrusivo. Aqui só confirmamos se
        # existe um perfil salvo com dados de sessão — a confirmação
        # definitiva acontece na hora de postar.
        try:
            perfil_dir = self.conta_ativa.get("perfil_dir", PERFIL_DIR)
            cookies_path_candidatos = [
                os.path.join(perfil_dir, "Default", "Network", "Cookies"),
                os.path.join(perfil_dir, "Default", "Cookies"),
            ]
            tem_sessao = any(os.path.exists(p) and os.path.getsize(p) > 0
                              for p in cookies_path_candidatos)
            if tem_sessao:
                sessao_ok, sessao_msg, sessao_aviso = True, "Perfil salvo", False
            else:
                sessao_ok, sessao_msg, sessao_aviso = False, "Nenhuma sessão salva", True
        except Exception:
            sessao_ok, sessao_msg, sessao_aviso = False, "Não verificado", True
        self.after(0, lambda: self._health_set("sessao", sessao_ok, sessao_msg, aviso=sessao_aviso))

        # ── Resumo no log — só uma vez, silencioso se estiver tudo certo ──
        def _resumo():
            if not internet_ok:
                self.log("❌ Diagnóstico: sem conexão com a internet agora. "
                          "O bot precisa de internet pra postar no Facebook.")
            if not chromium_ok:
                self.log("❌ Diagnóstico: o Chromium do Playwright não foi encontrado. "
                          "Reinstale o programa ou rode 'playwright install chromium'.")
            if not sessao_ok:
                self.log("⚠️ Diagnóstico: nenhuma sessão salva do Facebook para esta conta. "
                          "Na próxima postagem o navegador vai pedir login.")
            if internet_ok and chromium_ok and sessao_ok:
                self.log("🩺 Diagnóstico do sistema: tudo certo — internet, Chromium e sessão OK.")
        self.after(0, _resumo)

    # ════════════════════════════════════════════════════════════════════
    # AUTO-ATUALIZAÇÃO
    # ════════════════════════════════════════════════════════════════════
    # Checa, de forma silenciosa e em background, se existe uma versão mais
    # nova publicada (ver UPDATE_MANIFEST_URL lá no topo do arquivo). Se
    # houver, avisa e — quando o app está rodando como .exe empacotado —
    # se oferece pra baixar e instalar sozinho, sem precisar que você
    # reenvie o arquivo pra cada cliente manualmente.
    def _checar_atualizacao(self, manual=False):
        if not UPDATE_MANIFEST_URL:
            if manual:
                ui_aviso(self, "Auto-atualização não configurada",
                         "Nenhum endereço de verificação de atualização foi "
                         "configurado nesta cópia do programa.", tipo="info")
            return
        threading.Thread(target=self._checar_atualizacao_thread, args=(manual,), daemon=True).start()

    def _checar_atualizacao_thread(self, manual=False):
        try:
            with urllib.request.urlopen(UPDATE_MANIFEST_URL, timeout=8) as resp:
                manifesto = json.loads(resp.read().decode("utf-8"))
            versao_remota = str(manifesto.get("versao", "")).strip()
            url_download  = manifesto.get("url_download", "")
            notas         = manifesto.get("notas", "")
        except Exception as e:
            erro_msg = str(e)
            if manual:
                self.after(0, lambda: self.log_erro("Erro ao checar atualização", erro_msg))
            return

        if versao_remota and _versao_mais_nova(versao_remota, APP_VERSION):
            self.after(0, lambda: self._notificar_atualizacao(versao_remota, url_download, notas))
        elif manual:
            self.after(0, lambda: ui_aviso(
                self, "Tudo em dia",
                f"Você já está na versão mais recente (v{APP_VERSION}).", tipo="sucesso"))

    def _notificar_atualizacao(self, versao_remota, url_download, notas):
        self.log(f"🚀 Nova versão disponível: v{versao_remota} (você está na v{APP_VERSION}).")

        # Deixa um rastro visual permanente no link do topo — antes, se o
        # usuário fechasse o diálogo (ou nem visse, porque estava com o
        # navegador em foco), a única pista de que existia atualização
        # sumia por completo. Agora o link "Verificar atualizações" vira
        # um aviso chamativo até o usuário agir, então dá pra perceber a
        # qualquer momento, não só no instante exato em que o diálogo abriu.
        self._update_pendente = (versao_remota, url_download, notas)
        self.link_att.configure(
            text=f"🚀  Nova versão v{versao_remota} disponível — clique aqui",
            text_color=AMBER, font=F(9.5, "bold"))
        self.link_att.unbind("<Button-1>")
        self.link_att.bind("<Button-1>",
                            lambda _e: self._notificar_atualizacao(versao_remota, url_download, notas))

        mensagem = f"Uma nova versão do Vendas Pro está disponível: v{versao_remota}.\n"
        if notas:
            mensagem += f"\nNovidades:\n{notas}\n"

        if not url_download:
            ui_aviso(self, "Nova versão disponível", mensagem, tipo="info")
            return

        pode_auto_instalar = getattr(sys, "frozen", False) and platform.system() == "Windows"
        if pode_auto_instalar:
            mensagem += ("\nDeseja baixar e instalar agora? O programa vai fechar e "
                         "reabrir sozinho já na versão nova.")
            if ui_confirm(self, "Atualização disponível", mensagem,
                          texto_confirmar="Atualizar agora"):
                self._baixar_e_instalar_atualizacao(url_download)
        else:
            mensagem += f"\nBaixe a versão nova em:\n{url_download}"
            ui_aviso(self, "Nova versão disponível", mensagem, tipo="info")

    def _baixar_e_instalar_atualizacao(self, url_download):
        self.log("⬇️ Baixando atualização...")
        threading.Thread(target=self._baixar_atualizacao_thread,
                          args=(url_download,), daemon=True).start()

    def _baixar_atualizacao_thread(self, url_download):
        try:
            tmp_dir  = tempfile.mkdtemp(prefix="vendaspro_update_")
            novo_exe = os.path.join(tmp_dir, "VendasPro_novo.exe")
            urllib.request.urlretrieve(url_download, novo_exe)
            if not os.path.exists(novo_exe) or os.path.getsize(novo_exe) < 1_000_000:
                raise RuntimeError("O arquivo baixado veio incompleto ou vazio.")
            self.after(0, lambda: self._instalar_atualizacao(novo_exe))
        except Exception as e:
            erro_msg = str(e)
            self.after(0, lambda: self.log_erro("Erro ao baixar atualização", erro_msg))
            self.after(0, lambda: ui_aviso(
                self, "Não foi possível atualizar",
                "Não consegui baixar a atualização. Veja o log de execução "
                "para o detalhe técnico, ou baixe manualmente pelo link "
                "informado.", tipo="erro"))

    def _instalar_atualizacao(self, novo_exe):
        """Troca o .exe atual pelo baixado e reabre. O Windows não deixa
        sobrescrever um .exe enquanto ele está rodando, então usamos um
        script .bat descartável que espera este processo fechar, faz a
        troca, reabre o programa e se autodestrói."""
        try:
            exe_atual = os.path.abspath(sys.executable)
            pid_atual = os.getpid()
            bat_path  = os.path.join(tempfile.gettempdir(), "vendaspro_atualizar.bat")
            conteudo_bat = (
                "@echo off\n"
                ":esperar\n"
                f'tasklist /FI "PID eq {pid_atual}" 2>NUL | find "{pid_atual}" >NUL\n'
                "if not errorlevel 1 (\n"
                "    timeout /t 1 /nobreak >NUL\n"
                "    goto esperar\n"
                ")\n"
                f'copy /Y "{novo_exe}" "{exe_atual}" >NUL\n'
                f'start "" "{exe_atual}"\n'
                'del "%~f0"\n'
            )
            with open(bat_path, "w", encoding="utf-8") as f:
                f.write(conteudo_bat)
            subprocess.Popen(["cmd", "/c", "start", "", "/min", bat_path],
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.log("✅ Atualização baixada. Fechando para concluir a instalação...")
            self.after(800, lambda: os._exit(0))
        except Exception as e:
            self.log_erro("Erro ao instalar atualização", e)
            ui_aviso(self, "Não foi possível instalar",
                     "Baixei a atualização, mas não consegui aplicá-la "
                     "automaticamente. Veja o log de execução para detalhes.",
                     tipo="erro")

    def _build_config_panel(self):
        def section_label(parent, text):
            ctk.CTkLabel(parent, text=text,
                         font=F(9.5, "bold"),
                         text_color=TXT_FAINT).pack(anchor="w", padx=2, pady=(12, 4))

        def sep(parent):
            ctk.CTkFrame(parent, height=1, fg_color=BORDER_SOFT).pack(fill="x", pady=6)

        def styled_check(parent, text, default_on=False):
            cb = ctk.CTkCheckBox(parent, text=text,
                                 font=F(11), text_color=TXT_PRIMARY,
                                 fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                 checkmark_color=BG_BASE, border_color=BORDER)
            cb.pack(anchor="w", padx=2, pady=3)
            if default_on:
                cb.select()
            return cb

        config_scroll = ctk.CTkScrollableFrame(
            self.right_frame, height=230,
            fg_color="transparent",
            scrollbar_button_color=BORDER,
            scrollbar_button_hover_color=ACCENT,
            label_text="⚙️  Configurações",
            label_font=F(12, "bold"),
            label_text_color=TXT_PRIMARY,
            label_fg_color=BG_HEADER,
            corner_radius=RADIUS_MD,
        )
        config_scroll.grid(row=1, column=0, sticky="ew", padx=14, pady=(14, 6))
        config_scroll.grid_columnconfigure(0, weight=1)

        section_label(config_scroll, "LOGÍSTICA")
        self.check_meetup   = styled_check(config_scroll, "Encontro público",  True)
        self.check_retirada = styled_check(config_scroll, "Retirada",           True)
        self.check_entrega  = styled_check(config_scroll, "Entrega",            False)

        sep(config_scroll)
        section_label(config_scroll, "COMPORTAMENTO DO BOT")
        self.check_typing   = styled_check(config_scroll, "Digitação humana (mais seguro)", True)
        self.check_headless = styled_check(config_scroll, "Modo invisível 🕵️",             False)
        ctk.CTkLabel(config_scroll,
                     text="Requer login prévio com janela visível.",
                     font=ctk.CTkFont(size=9), text_color=TXT_MUTED,
                     ).pack(anchor="w", padx=20, pady=(0, 4))

        sep(config_scroll)
        section_label(config_scroll, "FOTOS POR ANÚNCIO")
        fotos_row = ctk.CTkFrame(config_scroll, fg_color="transparent")
        fotos_row.pack(fill="x", padx=2)
        ctk.CTkLabel(fotos_row, text="Limite:", font=ctk.CTkFont(size=11),
                     text_color=TXT_PRIMARY).pack(side="left")
        self.entry_limite_fotos = ctk.CTkEntry(
            fotos_row, width=56, height=28,
            fg_color=BG_INPUT, border_color=BORDER,
            font=ctk.CTkFont(size=11))
        self.entry_limite_fotos.insert(0, "10")
        self.entry_limite_fotos.pack(side="left", padx=8)
        ctk.CTkLabel(fotos_row, text="/ 20 máx.",
                     font=ctk.CTkFont(size=10), text_color=TXT_MUTED).pack(side="left")

        sep(config_scroll)
        section_label(config_scroll, "GRUPOS DO MARKETPLACE")
        self.check_grupos_auto = styled_check(
            config_scroll, "Marcar todos automaticamente", True)
        grupos_row = ctk.CTkFrame(config_scroll, fg_color="transparent")
        grupos_row.pack(fill="x", padx=2, pady=(2, 0))
        ctk.CTkLabel(grupos_row, text="Máx. por anúncio:",
                     font=ctk.CTkFont(size=11), text_color=TXT_PRIMARY).pack(side="left")
        self.entry_limite_grupos = ctk.CTkEntry(
            grupos_row, width=56, height=28,
            fg_color=BG_INPUT, border_color=BORDER,
            font=ctk.CTkFont(size=11))
        self.entry_limite_grupos.insert(0, "20")
        self.entry_limite_grupos.pack(side="left", padx=8)

        ctk.CTkLabel(config_scroll, text="✅  Só postar em grupos com estas palavras no nome:",
                     font=F(10.5), text_color=TXT_PRIMARY,
                     wraplength=270, justify="left").pack(anchor="w", padx=2, pady=(10, 3))
        self.entry_grupos_permitidos = ctk.CTkTextbox(
            config_scroll, height=64,
            fg_color=BG_INPUT, border_width=1, border_color=BORDER,
            corner_radius=RADIUS_SM, font=F(11), text_color=TXT_PRIMARY,
            wrap="word")
        self.entry_grupos_permitidos.pack(fill="x", padx=2, pady=(0, 2))
        self.entry_grupos_permitidos.insert("1.0", config_get("grupos_palavras_permitidas", ""))
        ctk.CTkLabel(config_scroll,
                     text="Separe por vírgula. Ex.: venda, rolinho, classificados, compra e venda pelotas. "
                          "Deixe em branco pra marcar qualquer grupo (sem filtro).",
                     font=F(9), text_color=TXT_FAINT,
                     wraplength=270, justify="left").pack(anchor="w", padx=2, pady=(0, 2))

        ctk.CTkLabel(config_scroll, text="🚫  Bloquear grupos com estas palavras no nome:",
                     font=F(10.5), text_color=TXT_PRIMARY,
                     wraplength=270, justify="left").pack(anchor="w", padx=2, pady=(10, 3))
        self.entry_grupos_bloqueados = ctk.CTkTextbox(
            config_scroll, height=64,
            fg_color=BG_INPUT, border_width=1, border_color=BORDER,
            corner_radius=RADIUS_SM, font=F(11), text_color=TXT_PRIMARY,
            wrap="word")
        self.entry_grupos_bloqueados.pack(fill="x", padx=2, pady=(0, 2))
        self.entry_grupos_bloqueados.insert("1.0", config_get("grupos_palavras_bloqueadas", ""))
        ctk.CTkLabel(config_scroll,
                     text="Separe por vírgula. Ex.: São Paulo, SP, revenda",
                     font=F(9), text_color=TXT_FAINT,
                     wraplength=270, justify="left").pack(anchor="w", padx=2, pady=(0, 2))

    # ════════════════════════════════════════════════════════════════════
    # BACKUP / EXPORTAÇÃO DE DADOS
    # ════════════════════════════════════════════════════════════════════
    # O medo nº1 de quem paga por um programa desses é perder tudo se o PC
    # formatar. Aqui exportamos produtos, anúncios, métricas e agendamentos
    # de TODAS as contas num único .zip que o cliente guarda onde quiser
    # (pen drive, Google Drive etc.), e importamos de volta em caso de
    # reinstalação. Não inclui a sessão do navegador (perfil_bot) — é só
    # fazer login de novo, o que é rápido; o que dói perder de verdade é o
    # catálogo e o histórico de postagens.
    def _exportar_backup(self):
        caminho = filedialog.asksaveasfilename(
            title="Salvar backup",
            defaultextension=".zip",
            initialfile=f"backup_vendaspro_{datetime.now().strftime('%Y-%m-%d_%H%M')}.zip",
            filetypes=[("Arquivo de backup (.zip)", "*.zip")],
        )
        if not caminho:
            return
        try:
            contas = contas_listar()
            manifesto = {
                "versao": APP_VERSION,
                "gerado_em": datetime.now().strftime("%d/%m/%Y %H:%M"),
                "contas": [],
            }
            with zipfile.ZipFile(caminho, "w", zipfile.ZIP_DEFLATED) as zf:
                if os.path.exists(CONTAS_DB):
                    zf.write(CONTAS_DB, arcname="contas.db")
                for c in contas:
                    slug = re.sub(r'[^a-zA-Z0-9_]', '_', c["nome"].strip().lower())[:30]
                    if os.path.exists(c["db_path"]):
                        arcname = f"contas_dados/{slug}.db"
                        zf.write(c["db_path"], arcname=arcname)
                        manifesto["contas"].append({"nome": c["nome"], "arquivo": arcname})
                zf.writestr("manifesto.json", json.dumps(manifesto, ensure_ascii=False, indent=2))

            self.log(f"💾 Backup exportado com sucesso: {caminho}")
            ui_aviso(
                self, "Backup exportado",
                f"Backup salvo em:\n{caminho}\n\n"
                "Guarde esse arquivo num lugar seguro (pen drive, nuvem etc.) "
                "— é ele que traz seus produtos e anúncios de volta se o "
                "computador precisar ser formatado ou trocado.",
                tipo="sucesso",
            )
        except Exception as e:
            self.log_erro("Erro ao exportar backup", e)
            ui_aviso(self, "Não foi possível exportar",
                     "Não consegui criar o arquivo de backup. Veja o log de "
                     "execução (📁 pasta) para o detalhe técnico.", tipo="erro")

    def _importar_backup(self):
        caminho = filedialog.askopenfilename(
            title="Selecionar arquivo de backup",
            filetypes=[("Arquivo de backup (.zip)", "*.zip")],
        )
        if not caminho:
            return
        if not ui_confirm(
            self, "Importar backup",
            "Isso vai trazer de volta as contas e produtos salvos nesse "
            "backup.\n\nContas com o mesmo nome que já existirem aqui terão "
            "seus dados SUBSTITUÍDOS pelos do backup. Contas novas do "
            "backup serão criadas automaticamente.\n\nDeseja continuar?",
            texto_confirmar="Importar", perigo=True,
        ):
            return

        try:
            with zipfile.ZipFile(caminho, "r") as zf:
                if "manifesto.json" not in zf.namelist():
                    ui_aviso(self, "Backup inválido",
                             "Esse arquivo não parece ser um backup do Vendas "
                             "Pro (faltou o manifesto.json).", tipo="erro")
                    return
                manifesto = json.loads(zf.read("manifesto.json").decode("utf-8"))

                with tempfile.TemporaryDirectory() as tmp:
                    zf.extractall(tmp)
                    contas_existentes = {c["nome"]: c for c in contas_listar()}
                    importadas = 0
                    for item in manifesto.get("contas", []):
                        origem = os.path.join(tmp, item["arquivo"])
                        if not os.path.exists(origem):
                            continue
                        nome_c = item["nome"]
                        if nome_c in contas_existentes:
                            destino = contas_existentes[nome_c]["db_path"]
                        else:
                            destino = contas_inserir(nome_c)["db_path"]
                        shutil.copyfile(origem, destino)
                        importadas += 1

            self.contas = contas_listar()
            self.om_conta.configure(values=[c["nome"] for c in self.contas])
            conta_atualizada = next(
                (c for c in self.contas if c["nome"] == self.conta_ativa["nome"]),
                self.contas[0])
            self.var_conta.set(conta_atualizada["nome"])
            self._aplicar_conta(conta_atualizada)

            self.log(f"✅ Backup importado: {importadas} conta(s) restaurada(s).")
            ui_aviso(self, "Backup importado",
                     f"{importadas} conta(s) restaurada(s) com sucesso.",
                     tipo="sucesso")
        except Exception as e:
            self.log_erro("Erro ao importar backup", e)
            ui_aviso(self, "Não foi possível importar",
                     "Não consegui ler esse arquivo de backup. Confira se é "
                     "um .zip gerado pelo botão \"Exportar backup\" deste "
                     "programa.", tipo="erro")

    # ════════════════════════════════════════════════════════════════════
    # ASSISTENTE DE PRIMEIRA EXECUÇÃO (ONBOARDING)
    # ════════════════════════════════════════════════════════════════════
    # Quem abre o app pela primeira vez cai numa tela vazia sem saber por
    # onde começar. Este guia flutuante (não-modal, de propósito — o
    # cliente precisa poder clicar em botões do app "por trás" dele, como
    # o de cadastrar produto) leva a pessoa em 3 passos: conhecer a conta,
    # cadastrar o primeiro produto e entender o Modo Teste antes de
    # publicar de verdade. Só aparece sozinho uma vez; depois disso fica
    # disponível a qualquer momento pelo botão "🧭" na barra superior.
    def _checar_onboarding(self):
        if config_get("onboarding_concluido", "0") == "1":
            return
        self._abrir_onboarding()

    def _abrir_onboarding(self, *_args):
        if getattr(self, "_win_onboarding", None) is not None:
            try:
                self._win_onboarding.lift()
                self._win_onboarding.focus_force()
                return
            except Exception:
                pass

        win = ctk.CTkToplevel(self)
        win.title("Bem-vindo(a) ao Vendas Pro")
        win.configure(fg_color=BG_SIDEBAR)
        win.resizable(False, False)
        win.attributes("-topmost", True)
        win.protocol("WM_DELETE_WINDOW",
                      lambda: self._fechar_onboarding(marcar_concluido=True))
        self._win_onboarding = win
        self._onb_poll_id    = None
        self._onb_passo      = 1
        self._onb_total_passos = 4

        self._onb_wrap = ctk.CTkFrame(win, fg_color="transparent")
        self._onb_wrap.pack(padx=26, pady=22, fill="both", expand=True)

        self._onb_render_passo()

        win.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width()  - win.winfo_width())  // 2
        y = self.winfo_rooty() + (self.winfo_height() - win.winfo_height()) // 2
        win.geometry(f"+{max(x, 0)}+{max(y, 0)}")

    def _fechar_onboarding(self, marcar_concluido=False):
        if marcar_concluido:
            config_set("onboarding_concluido", "1")
        if getattr(self, "_onb_poll_id", None):
            try:
                self.after_cancel(self._onb_poll_id)
            except Exception:
                pass
            self._onb_poll_id = None
        win = getattr(self, "_win_onboarding", None)
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass
        self._win_onboarding = None

    def _onb_render_passo(self):
        for w in self._onb_wrap.winfo_children():
            w.destroy()
        wrap, passo = self._onb_wrap, self._onb_passo

        header = ctk.CTkFrame(wrap, fg_color="transparent")
        header.pack(fill="x")
        ctk.CTkLabel(header, text=f"PASSO {passo} DE {self._onb_total_passos}",
                     font=F(10, "bold"), text_color=ACCENT).pack(side="left")
        ctk.CTkButton(header, text="Pular tour", width=76, height=22,
                      fg_color="transparent", hover_color=BG_CARD,
                      text_color=TXT_MUTED, font=F(10),
                      command=lambda: self._fechar_onboarding(marcar_concluido=True)
                      ).pack(side="right")

        pontos = ctk.CTkFrame(wrap, fg_color="transparent")
        pontos.pack(fill="x", pady=(8, 16))
        for i in range(1, self._onb_total_passos + 1):
            ctk.CTkFrame(pontos, fg_color=(ACCENT if i <= passo else BORDER),
                         corner_radius=RADIUS_PILL, width=34, height=5
                         ).pack(side="left", padx=(0, 5))

        {1: self._onb_passo1, 2: self._onb_passo_login,
         3: self._onb_passo2, 4: self._onb_passo3}[passo](wrap)

    def _onb_footer(self, wrap, texto_avancar, cmd_avancar, avancar_habilitado=True):
        ctk.CTkFrame(wrap, fg_color=BORDER, height=1).pack(fill="x", pady=(18, 14))
        rodape = ctk.CTkFrame(wrap, fg_color="transparent")
        rodape.pack(fill="x")
        if self._onb_passo > 1:
            ctk.CTkButton(rodape, text="Voltar", width=90, height=36,
                          fg_color="transparent", hover_color=BG_CARD,
                          border_width=1, border_color=BORDER, text_color=TXT_MUTED,
                          font=F(11), command=self._onb_voltar
                          ).pack(side="left")
        self._onb_btn_avancar = ctk.CTkButton(
            rodape, text=texto_avancar, height=36, corner_radius=RADIUS_SM,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=BG_BASE,
            font=F(11.5, "bold"), command=cmd_avancar,
            state="normal" if avancar_habilitado else "disabled")
        self._onb_btn_avancar.pack(side="right")

    def _onb_voltar(self):
        self._onb_passo -= 1
        self._onb_render_passo()

    def _onb_ir_para(self, passo):
        self._onb_passo = passo
        self._onb_render_passo()

    # ── Passo 1: boas-vindas ────────────────────────────────────────────
    def _onb_passo1(self, wrap):
        ctk.CTkLabel(wrap, text="👋  Bem-vindo(a) ao Vendas Pro!",
                     font=F(17, "bold"), text_color=TXT_PRIMARY).pack(anchor="w")
        ctk.CTkLabel(
            wrap,
            text=(f"Você está na conta \"{self.conta_ativa['nome']}\" (dá pra "
                  "renomear a qualquer momento pelo ✎ ali em cima).\n\n"
                  "Em 3 passos rápidos você vai: cadastrar seu primeiro "
                  "produto, entender o Modo Teste e ficar pronto pra postar "
                  "de verdade — com segurança."),
            font=F(12), text_color=TXT_MUTED, justify="left", wraplength=380
        ).pack(anchor="w", pady=(10, 0))
        self._onb_footer(wrap, "Vamos lá  →", lambda: self._onb_ir_para(2))

    # ── Passo 2: login no Facebook ──────────────────────────────────────
    def _onb_passo_login(self, wrap):
        """Passo dedicado a confirmar o login ANTES de seguir pro resto —
        evita o caso comum de o usuário terminar o tour achando que está
        tudo pronto e só descobrir que precisa logar na hora de postar,
        no meio de uma automação já iniciada."""
        ctk.CTkLabel(wrap, text="🔑  Entre na sua conta do Facebook",
                     font=F(17, "bold"), text_color=TXT_PRIMARY).pack(anchor="w")
        ctk.CTkLabel(
            wrap,
            text=("O bot precisa que você esteja logado no Facebook para "
                  "criar anúncios. Clique no botão abaixo: vamos abrir um "
                  "navegador só para isso — se pedir login, faça normalmente "
                  "(nós nunca vemos nem guardamos sua senha). Depois é só "
                  "fechar a janela do navegador que volta pra cá sozinho."),
            font=F(12), text_color=TXT_MUTED, justify="left", wraplength=380
        ).pack(anchor="w", pady=(10, 14))

        tem_sessao_inicial = self._tem_sessao_salva()
        self._onb_status_login = ctk.CTkLabel(
            wrap,
            text=("✅  Já existe um login salvo para esta conta." if tem_sessao_inicial
                  else "Ainda não detectei um login salvo para esta conta."),
            font=F(11, "bold"), text_color=(GREEN if tem_sessao_inicial else AMBER))
        self._onb_status_login.pack(anchor="w", pady=(0, 12))

        ctk.CTkButton(
            wrap, text="🌐  Abrir navegador e entrar no Facebook", height=40,
            corner_radius=RADIUS_SM, fg_color=GREEN, hover_color=GREEN_HOVER,
            text_color=BG_BASE, font=F(12, "bold"),
            command=self.testar_login
        ).pack(fill="x")

        self._onb_footer(
            wrap,
            "Continuar  →" if tem_sessao_inicial else "Pular por agora  →",
            lambda: self._onb_ir_para(3),
            avancar_habilitado=True,
        )
        self._onb_poll_passo_login()

    def _tem_sessao_salva(self):
        try:
            perfil_dir = self.conta_ativa.get("perfil_dir", PERFIL_DIR)
            candidatos = [
                os.path.join(perfil_dir, "Default", "Network", "Cookies"),
                os.path.join(perfil_dir, "Default", "Cookies"),
            ]
            return any(os.path.exists(p) and os.path.getsize(p) > 0 for p in candidatos)
        except Exception:
            return False

    def _onb_poll_passo_login(self):
        """Enquanto o passo de login estiver na tela, checa periodicamente
        se uma sessão foi salva (ex.: usuário logou e fechou o navegador),
        pra atualizar o status sozinho sem precisar de outra ação."""
        if getattr(self, "_win_onboarding", None) is None or self._onb_passo != 2:
            return
        try:
            if self._tem_sessao_salva():
                self._onb_status_login.configure(
                    text="✅  Login confirmado! Pode continuar.", text_color=GREEN)
                self._onb_btn_avancar.configure(state="normal", text="Continuar  →")
        except Exception:
            return
        self._onb_poll_id = self.after(1200, self._onb_poll_passo_login)

    # ── Passo 3: cadastrar primeiro produto ─────────────────────────────
    def _onb_passo2(self, wrap):
        ctk.CTkLabel(wrap, text="📦  Cadastre seu primeiro produto",
                     font=F(17, "bold"), text_color=TXT_PRIMARY).pack(anchor="w")
        ctk.CTkLabel(
            wrap,
            text=("Título, preço, categoria, condição, descrição e a pasta "
                  "com as fotos. É esse cadastro que o bot usa pra montar o "
                  "anúncio no Facebook."),
            font=F(12), text_color=TXT_MUTED, justify="left", wraplength=380
        ).pack(anchor="w", pady=(10, 14))

        tem_produto = len(db_get_all()) > 0
        self._onb_status2 = ctk.CTkLabel(
            wrap,
            text=("✅  Você já tem produtos cadastrados nesta conta!" if tem_produto
                  else "Ainda sem produtos cadastrados nesta conta."),
            font=F(11, "bold"), text_color=(GREEN if tem_produto else AMBER))
        self._onb_status2.pack(anchor="w", pady=(0, 12))

        ctk.CTkButton(
            wrap, text="➕  Cadastrar meu primeiro produto", height=40,
            corner_radius=RADIUS_SM, fg_color=GREEN, hover_color=GREEN_HOVER,
            text_color=BG_BASE, font=F(12, "bold"),
            command=self.abrir_form_produto
        ).pack(fill="x")

        self._onb_footer(
            wrap,
            "Continuar  →" if tem_produto else "Cadastre um produto para continuar",
            lambda: self._onb_ir_para(4),
            avancar_habilitado=tem_produto,
        )
        self._onb_poll_passo2()

    def _onb_poll_passo2(self):
        """Enquanto este passo estiver na tela, checa periodicamente se um
        produto foi salvo, pra liberar o botão Continuar sozinho — o
        usuário só precisa fechar a janela de cadastro que já avança."""
        if getattr(self, "_win_onboarding", None) is None or self._onb_passo != 3:
            return
        try:
            if len(db_get_all()) > 0:
                self._onb_status2.configure(
                    text="✅  Produto cadastrado! Pode continuar.", text_color=GREEN)
                self._onb_btn_avancar.configure(state="normal", text="Continuar  →")
        except Exception:
            return
        self._onb_poll_id = self.after(1200, self._onb_poll_passo2)

    # ── Passo 3: Modo Teste ─────────────────────────────────────────────
    def _onb_passo3(self, wrap):
        ctk.CTkLabel(wrap, text="🧪  Rode em Modo Teste antes de publicar",
                     font=F(17, "bold"), text_color=TXT_PRIMARY).pack(anchor="w")
        ctk.CTkLabel(
            wrap,
            text=("Com o Modo Teste ativado, o bot preenche o formulário do "
                  "anúncio igual faria de verdade, salva um print de cada "
                  "etapa e PARA antes de clicar em Publicar. É a forma mais "
                  "segura de ver o bot em ação sem colocar nada no ar ainda."),
            font=F(12), text_color=TXT_MUTED, justify="left", wraplength=380
        ).pack(anchor="w", pady=(10, 14))

        card = elevated_card(wrap)
        card.pack(fill="x", pady=(0, 6))
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=14, pady=12)
        ctk.CTkCheckBox(
            inner, text="🧪  Ativar Modo Teste agora",
            variable=self.var_dry_run, command=self._toggle_dry_run,
            font=F(11.5), text_color=AMBER, fg_color=AMBER,
            hover_color="#d97706", checkmark_color=BG_BASE, border_color=AMBER,
        ).pack(anchor="w")
        ctk.CTkLabel(
            inner,
            text="Quando estiver confiante, é só desmarcar essa opção na "
                 "barra lateral pra postar de verdade.",
            font=F(10), text_color=TXT_FAINT, justify="left", wraplength=340
        ).pack(anchor="w", pady=(6, 0))

        self._onb_footer(wrap, "Concluir tour  ✓",
                          lambda: self._fechar_onboarding(marcar_concluido=True))

    # ════════════════════════════════════════════════════════════════════
    # MULTI-CONTAS — métodos da UI
    # ════════════════════════════════════════════════════════════════════
    def _aplicar_conta(self, conta, init=False):
        """Ativa uma conta: atualiza banco global, título e recarrega listas."""
        self.conta_ativa = conta
        set_active_db(conta["db_path"])
        db_setup()  # cria tabelas no banco desta conta se ainda não existirem
        if not init:
            self.title(f"Vendas Pro — {conta['nome']}")
            self.renderizar_lista_produtos()
            self.renderizar_lista_anuncios()
            self.renderizar_metricas()
            if hasattr(self, "resumo_produtos_ativos"):
                self.atualizar_resumo()
            self.log(f"✅ Conta ativa: {conta['nome']} ({conta['db_path']})")
        else:
            self.title(f"Vendas Pro — {conta['nome']}")

    def _on_trocar_conta(self, nome_escolhido):
        """Chamado pelo OptionMenu ao trocar de conta."""
        conta = next((c for c in self.contas if c["nome"] == nome_escolhido), None)
        if conta:
            self._aplicar_conta(conta)

    def _atualizar_om_contas(self):
        """Recarrega a lista de contas no OptionMenu."""
        self.contas = contas_listar()
        nomes = [c["nome"] for c in self.contas]
        self.om_conta.configure(values=nomes)
        self.var_conta.set(self.conta_ativa["nome"])

    def _dialog_nova_conta(self):
        """Abre dialog para criar nova conta."""
        dialog = ctk.CTkToplevel(self)
        dialog.title("Nova Conta")
        dialog.geometry("360x160")
        dialog.grab_set()
        dialog.resizable(False, False)

        ctk.CTkLabel(dialog, text="Nome da nova conta:",
                     font=ctk.CTkFont(size=13)).pack(pady=(20, 6))
        entry = ctk.CTkEntry(dialog, width=280, placeholder_text="Ex: João Silva")
        entry.pack(pady=4)
        entry.focus()

        def confirmar():
            nome = entry.get().strip()
            if not nome:
                return
            # Verifica duplicata
            if any(c["nome"].lower() == nome.lower() for c in self.contas):
                ui_aviso(dialog, "Nome repetido",
                    f"Já existe uma conta com o nome '{nome}'.", tipo="aviso")
                return
            nova = contas_inserir(nome)
            self.contas = contas_listar()
            self._atualizar_om_contas()
            # Muda para a nova conta automaticamente
            nova_completa = next(c for c in self.contas if c["nome"] == nova["nome"])
            self.var_conta.set(nova_completa["nome"])
            self._aplicar_conta(nova_completa)
            dialog.destroy()

        entry.bind("<Return>", lambda e: confirmar())
        ctk.CTkButton(dialog, text="✅ Criar", command=confirmar,
                      fg_color="#2ecc71", hover_color="#27ae60").pack(pady=12)

    def _dialog_renomear_conta(self):
        """Abre dialog para renomear a conta ativa."""
        dialog = ctk.CTkToplevel(self)
        dialog.title("Renomear Conta")
        dialog.geometry("360x160")
        dialog.grab_set()
        dialog.resizable(False, False)

        ctk.CTkLabel(dialog, text=f"Novo nome para '{self.conta_ativa['nome']}':",
                     font=ctk.CTkFont(size=13)).pack(pady=(20, 6))
        entry = ctk.CTkEntry(dialog, width=280)
        entry.insert(0, self.conta_ativa["nome"])
        entry.pack(pady=4)
        entry.focus()

        def confirmar():
            novo_nome = entry.get().strip()
            if not novo_nome or novo_nome == self.conta_ativa["nome"]:
                dialog.destroy()
                return
            if any(c["nome"].lower() == novo_nome.lower()
                   and c["id"] != self.conta_ativa["id"] for c in self.contas):
                ui_aviso(dialog, "Nome repetido",
                    f"Já existe outra conta com o nome '{novo_nome}'.", tipo="aviso")
                return
            contas_renomear(self.conta_ativa["id"], novo_nome)
            self.contas = contas_listar()
            self.conta_ativa = next(c for c in self.contas
                                    if c["id"] == self.conta_ativa["id"])
            self._atualizar_om_contas()
            self.title(f"Vendas Pro — {self.conta_ativa['nome']}")
            self.log(f"✅ Conta renomeada para '{novo_nome}'.")
            dialog.destroy()

        entry.bind("<Return>", lambda e: confirmar())
        ctk.CTkButton(dialog, text="✅ Salvar", command=confirmar).pack(pady=12)

    def _dialog_excluir_conta(self):
        """Confirma e exclui a conta ativa (não apaga o arquivo .db)."""
        if len(self.contas) <= 1:
            ui_aviso(self, "Ação bloqueada",
                "Não é possível excluir a única conta.\nCrie outra conta antes.",
                tipo="aviso")
            return

        nome = self.conta_ativa["nome"]
        msg = ("Excluir a conta '" + nome + "'?\n\n"
               "Os dados (" + self.conta_ativa['db_path'] + ") NÃO serão apagados.\n"
               "O perfil do browser também é mantido.")
        resp = ui_confirm(self, "Excluir conta", msg, texto_confirmar="Excluir", perigo=True)
        if not resp:
            return

        conta_id = self.conta_ativa["id"]
        contas_deletar(conta_id)
        self.contas = contas_listar()
        self._aplicar_conta(self.contas[0])
        self._atualizar_om_contas()
        self.log(f"🗑️ Conta '{nome}' removida da lista (dados preservados no disco).")

    # ════════════════════════════════════════════════════════════════════
    # LOG
    # ════════════════════════════════════════════════════════════════════
    def log(self, msg):
        ts = datetime.now().strftime("%H:%M:%S")
        linha = f"[{ts}] {msg}"

        def _w():
            self.log_text.insert("end", linha + "\n")
            self.log_text.see("end")
        self.after(0, _w)

        self._gravar_log_em_arquivo(linha)

    def _gravar_log_em_arquivo(self, linha):
        """Grava cada linha do log também em disco — se o app fechar (ou
        travar) no meio de uma automação, a tela some mas o arquivo fica,
        o que é a diferença entre conseguir investigar o que aconteceu e
        não ter nenhuma pista. Nunca deve derrubar o app por causa disso."""
        try:
            os.makedirs(LOGS_DIR, exist_ok=True)
            conta = getattr(self, "conta_ativa", None)
            nome_conta = re.sub(r'[^a-zA-Z0-9_]', '_', (conta or {}).get("nome", "geral").strip().lower())[:30] \
                         if conta else "geral"
            nome_arquivo = f"{datetime.now().strftime('%Y-%m-%d')}_{nome_conta}.log"
            caminho = os.path.join(LOGS_DIR, nome_arquivo)
            with self._log_file_lock:
                with open(caminho, "a", encoding="utf-8") as f:
                    f.write(linha + "\n")
        except Exception:
            pass

    def _abrir_pasta_logs(self):
        """Abre a pasta de logs no explorador de arquivos do sistema —
        facilita muito o suporte: o cliente só arrasta o arquivo do dia
        pra você em vez de tentar copiar/colar texto da tela."""
        try:
            os.makedirs(LOGS_DIR, exist_ok=True)
            sistema = platform.system()
            if sistema == "Windows":
                os.startfile(LOGS_DIR)
            elif sistema == "Darwin":
                subprocess.Popen(["open", LOGS_DIR])
            else:
                subprocess.Popen(["xdg-open", LOGS_DIR])
        except Exception as e:
            ui_aviso(self, "Não foi possível abrir a pasta",
                     f"A pasta de logs fica em:\n{LOGS_DIR}\n\n"
                     f"Não consegui abri-la automaticamente ({e}).",
                     tipo="aviso")

    def _copiar_log(self):
        """Copia todo o conteúdo do log atual pra área de transferência —
        pensado pro cliente mandar num print/mensagem de suporte sem
        precisar selecionar texto manualmente numa caixa pequena."""
        try:
            conteudo = self.log_text.get("1.0", "end").strip()
            if not conteudo:
                ui_aviso(self, "Log vazio", "Não há nada no log para copiar ainda.", tipo="info")
                return
            self.clipboard_clear()
            self.clipboard_append(conteudo)
            self.update()  # garante que a área de transferência recebeu o conteúdo antes de seguir
            ui_aviso(self, "Copiado", "O log foi copiado para a área de transferência.", tipo="sucesso")
        except Exception as e:
            ui_aviso(self, "Não foi possível copiar",
                     f"Não consegui acessar a área de transferência ({e}).", tipo="erro")

    def log_erro(self, contexto, e, icone="❌"):
        """Registra uma falha no log em linguagem simples (o que aconteceu
        e o que fazer), com o detalhe técnico numa segunda linha discreta —
        pra quem for reportar o problema, sem assustar quem só quer vender."""
        amigavel, detalhe = humanizar_erro(e)
        self.log(f"{icone} {contexto}: {amigavel}")
        self.log(f"    🔧 detalhe técnico: {detalhe[:200]}")

    # ════════════════════════════════════════════════════════════════════
    # ABA PRODUTOS — renderização
    # ════════════════════════════════════════════════════════════════════
    def _focar_busca_produtos(self, event=None):
        """Atalho Ctrl+F global: pula pra aba Produtos e coloca o cursor
        direto no campo de busca, de qualquer tela do app."""
        try:
            self._navegar_para("produtos")
            self.entry_busca_produtos.focus_set()
            self.entry_busca_produtos.select_range(0, "end")
        except Exception:
            pass
        return "break"

    def renderizar_lista_produtos(self):
        for w in self.product_rows:
            w.destroy()
        self.product_rows.clear()

        produtos = db_get_all()
        self._atualizar_kpis_produtos(produtos)

        termo_busca = _normalizar_texto(self.var_busca_produtos.get().strip()) \
            if hasattr(self, "var_busca_produtos") else ""
        if termo_busca:
            produtos = [
                p for p in produtos
                if termo_busca in _normalizar_texto(p.get('titulo') or "")
                or termo_busca in _normalizar_texto(p.get('categoria') or "")
            ]

        if not produtos:
            if termo_busca:
                state = empty_state(self.scroll_produtos, "🔍", "Nenhum produto encontrado",
                                     f"Nada bateu com \"{self.var_busca_produtos.get().strip()}\". "
                                     f"Tente outro termo ou limpe a busca.")
            else:
                state = empty_state(self.scroll_produtos, "📦", "Nenhum produto cadastrado ainda",
                                     "Clique em \"➕ Novo Produto\" acima para montar seu primeiro anúncio.")
            self.product_rows.append(state)
            return

        ids_atuais = {p['id'] for p in produtos}
        for pid in list(self.product_vars.keys()):
            if pid not in ids_atuais:
                del self.product_vars[pid]

        for p in produtos:
            if p['id'] not in self.product_vars:
                self.product_vars[p['id']] = ctk.BooleanVar(value=False)
            # Qualquer alteração na seleção atualiza o contador do dashboard.
            var = self.product_vars[p['id']]
            var.trace_add("write", lambda *_a: self._atualizar_kpi_selecionados())

            card = elevated_card(self.scroll_produtos)
            card.pack(fill="x", pady=4, padx=2)

            # ── coluna esquerda: checkbox ────────────────────────────────
            ctk.CTkCheckBox(card, text="", variable=var,
                             width=20, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                             checkmark_color=BG_BASE, border_color=BORDER
                             ).pack(side="left", padx=(14, 8), pady=12)

            # ── coluna direita: botões ────────────────────────────────────
            btns = ctk.CTkFrame(card, fg_color="transparent")
            btns.pack(side="right", padx=10, pady=8)
            ctk.CTkButton(btns, text="✎  Editar", width=68, height=28,
                           corner_radius=RADIUS_SM,
                           fg_color=BG_INPUT, hover_color=BORDER,
                           font=F(10.5), text_color=TXT_PRIMARY,
                           command=lambda pid=p['id']: self.abrir_form_produto(pid)
                           ).pack(side="left", padx=2)
            ctk.CTkButton(btns, text="📤  Copiar", width=76, height=28,
                           corner_radius=RADIUS_SM,
                           fg_color="transparent", hover_color=BORDER,
                           border_width=1, border_color=ACCENT,
                           font=F(10.5), text_color=ACCENT,
                           command=lambda pid=p['id'], t=p['titulo']: self.copiar_produto(pid, t)
                           ).pack(side="left", padx=2)
            ctk.CTkButton(btns, text="🗑  Excluir", width=72, height=28,
                           corner_radius=RADIUS_SM,
                           fg_color="transparent", hover_color=RED,
                           border_width=1, border_color=RED,
                           font=F(10.5), text_color=RED,
                           command=lambda pid=p['id'], t=p['titulo']: self.confirmar_excluir(pid, t)
                           ).pack(side="left", padx=2)

            # ── conteúdo central ──────────────────────────────────────────
            info = ctk.CTkFrame(card, fg_color="transparent")
            info.pack(side="left", fill="x", expand=True, pady=10)

            titulo_curto = p['titulo'][:42] + "…" if len(p['titulo']) > 42 else p['titulo']
            ctk.CTkLabel(info, text=titulo_curto, anchor="w",
                          font=F(12.5, "bold"),
                          text_color=TXT_PRIMARY).pack(anchor="w")

            # Linha de metadados
            meta = ctk.CTkFrame(info, fg_color="transparent")
            meta.pack(anchor="w", fill="x", pady=(5, 0))

            ctk.CTkLabel(meta, text=f"R$ {p['preco']}",
                          font=F(12.5, "bold"),
                          text_color=GOLD).pack(side="left", padx=(0, 10))

            status = p.get('status') or "Pendente"
            cor_status = GREEN if status == "Postado" else AMBER
            pill(meta, status, cor_status).pack(side="left", padx=(0, 8))

            if p.get('categoria'):
                ctk.CTkLabel(meta, text=p['categoria'], font=F(9.5),
                              text_color=TXT_FAINT).pack(side="left", padx=(0, 8))
                if categoria_tem_risco_falha(p['categoria']):
                    pill(meta, "⚠️ categoria pode falhar", AMBER).pack(side="left", padx=(0, 8))

            n_fotos     = self._contar_fotos(p['pasta_fotos'])
            usadas      = len(db_get_fotos_ja_usadas(p['id']))
            disponiveis = max(0, n_fotos - usadas)
            pasta = p.get('pasta_fotos')
            if pasta and not os.path.isdir(pasta):
                pill(meta, "⚠️ pasta de fotos não encontrada", RED).pack(side="left", padx=(0, 8))
            elif not pasta:
                pill(meta, "sem pasta de fotos", TXT_FAINT).pack(side="left", padx=(0, 8))
            else:
                cor_fotos = TXT_MUTED if disponiveis > 0 else RED
                ctk.CTkLabel(meta, text=f"📷 {disponiveis}/{n_fotos} livres",
                              font=F(10), text_color=cor_fotos).pack(side="left")

            self.product_rows.append(card)

    def _atualizar_kpis_produtos(self, produtos=None):
        """Atualiza os cartões de indicadores (KPI) da aba Produtos."""
        if produtos is None:
            produtos = db_get_all()
        total     = len(produtos)
        postados  = sum(1 for p in produtos if (p.get('status') or 'Pendente') == 'Postado')
        pendentes = total - postados
        self.kpi_total.value_label.configure(text=str(total))
        self.kpi_pendentes.value_label.configure(text=str(pendentes))
        self.kpi_postados.value_label.configure(text=str(postados))
        self._atualizar_kpi_selecionados()

    def _atualizar_kpi_selecionados(self):
        if not hasattr(self, "kpi_selecionados"):
            return
        n = sum(1 for v in self.product_vars.values() if v.get())
        self.kpi_selecionados.value_label.configure(text=str(n))

    def _contar_fotos(self, pasta):
        if not pasta or not os.path.isdir(pasta):
            return 0
        return len([f for f in os.listdir(pasta) if f.lower().endswith(EXTENSOES_IMG)])

    def selecionar_tudo(self):
        for v in self.product_vars.values():
            v.set(True)

    def desmarcar_tudo(self):
        for v in self.product_vars.values():
            v.set(False)

    def resetar_fotos_usadas_geral(self):
        """Libera as fotos já usadas de TODOS os produtos de uma vez."""
        if not ui_confirm(
            self, "Resetar fotos usadas (todos os produtos)",
            "Isso vai liberar TODAS as fotos já usadas de TODOS os produtos,\n"
            "permitindo que sejam reutilizadas em novos anúncios.\n\n"
            "Os anúncios/postagens ativos não serão apagados,\n"
            "apenas o registro de quais fotos foram usadas.",
            texto_confirmar="Resetar"
        ):
            return
        qtd = db_resetar_fotos_usadas_geral()
        self.renderizar_lista_produtos()
        ui_aviso(self, "Fotos resetadas",
                 f"Fotos liberadas com sucesso em todos os produtos "
                 f"({qtd} postagem(ns) atualizadas).", tipo="sucesso")

    def confirmar_excluir(self, pid, titulo):
        if ui_confirm(self, "Excluir produto", f"Excluir '{titulo}' do banco de dados?",
                      texto_confirmar="Excluir", perigo=True):
            db_delete(pid)
            self.renderizar_lista_produtos()

    def copiar_produto(self, pid, titulo):
        """Abre o diálogo de cópia e replica o produto (título, preço,
        categoria, condição, descrição, tags, pasta de fotos e variações)
        para uma ou mais contas escolhidas pelo usuário, sem precisar
        recadastrar tudo manualmente na outra conta."""
        outras_contas = [c for c in self.contas if c['id'] != self.conta_ativa['id']]
        if not outras_contas:
            ui_aviso(self, "Só há uma conta cadastrada",
                     "Você ainda não tem outra conta para copiar este produto. "
                     "Crie uma nova conta no seletor de contas, no topo da tela, "
                     "e depois use o botão \"📤 Copiar\" de novo.",
                     tipo="info")
            return

        dlg = _DialogoCopiarProduto(self, titulo, outras_contas)
        self.wait_window(dlg)
        ids_escolhidos = dlg.result
        if not ids_escolhidos:
            return

        sucesso = 0
        falhas = []
        total_fotos_copiadas = 0
        alguma_copia_fisica = False
        for cid in ids_escolhidos:
            conta = next((c for c in outras_contas if c['id'] == cid), None)
            if not conta:
                continue
            try:
                # Pasta exclusiva pra fotos copiadas dessa conta, ao lado do
                # banco .db dela (ex.: 'conta_loja2.db' -> 'conta_loja2_fotos/').
                # Assim cada conta tem sua própria cópia física das fotos, e
                # não depende do caminho da pasta original continuar existindo
                # (nem de estar no mesmo computador).
                pasta_base = os.path.splitext(conta['db_path'])[0] + "_fotos"
                _novo_id, n_fotos, copiou_fisico = db_copiar_produto_para_conta(
                    pid, conta['db_path'], pasta_fotos_destino_base=pasta_base)
                sucesso += 1
                if copiou_fisico:
                    total_fotos_copiadas += n_fotos
                    alguma_copia_fisica = True
            except Exception as e:
                falhas.append(f"{conta['nome']}: {str(e)[:80]}")

        detalhe_fotos = ""
        if alguma_copia_fisica:
            detalhe_fotos = f"\n📷 {total_fotos_copiadas} foto(s) copiada(s) fisicamente para as novas contas."

        if sucesso and not falhas:
            plural = "conta" if sucesso == 1 else "contas"
            ui_aviso(self, "Produto copiado",
                     f"'{titulo[:40]}' foi copiado com sucesso para {sucesso} {plural}."
                     + detalhe_fotos,
                     tipo="sucesso")
        elif sucesso and falhas:
            ui_aviso(self, "Cópia parcial",
                     f"'{titulo[:40]}' foi copiado para {sucesso} conta(s), mas falhou em:\n"
                     + "\n".join(falhas) + detalhe_fotos,
                     tipo="aviso")
        elif falhas:
            ui_aviso(self, "Não foi possível copiar",
                     "Falha ao copiar para:\n" + "\n".join(falhas), tipo="erro")

    # ════════════════════════════════════════════════════════════════════
    # ABA ANÚNCIOS — renderização
    # ════════════════════════════════════════════════════════════════════
    def renderizar_lista_anuncios(self):
        for w in getattr(self, 'anuncio_rows', []):
            w.destroy()
        self.anuncio_rows = []

        postagens = db_get_todas_postagens()
        if not postagens:
            state = empty_state(self.scroll_anuncios, "📋", "Nenhum anúncio publicado ainda",
                                 "Assim que você postar produtos, eles aparecem aqui pra acompanhar.")
            self.anuncio_rows.append(state)
            return

        for post in postagens:
            ativo    = post.get('status') == 'Ativo'
            removido = post.get('status') == 'Removido'

            # Cor da borda esquerda indica status
            borda_cor = GREEN if ativo else (RED if removido else TXT_MUTED)

            card = elevated_card(self.scroll_anuncios,
                                  fg_color=BG_CARD if ativo else BG_CARD_ALT)
            card.pack(fill="x", pady=4, padx=2)

            # Faixa colorida lateral de status
            ctk.CTkFrame(card, fg_color=borda_cor, width=4, corner_radius=0
                         ).pack(side="left", fill="y", padx=(0, 12), pady=1)

            # Info principal
            titulo = post.get('titulo', f"Produto #{post['produto_id']}")
            info = ctk.CTkFrame(card, fg_color="transparent")
            info.pack(side="left", fill="x", expand=True, pady=10)

            ctk.CTkLabel(info, text=titulo[:40], anchor="w",
                          font=F(12.5, "bold"),
                          text_color=TXT_PRIMARY if ativo else TXT_MUTED
                          ).pack(anchor="w")

            # Linha de datas
            data_str = post.get('data_postagem', '—')
            renovado = post.get('ultima_renovacao')

            elegivel = False
            try:
                ref = renovado or data_str
                dt  = datetime.strptime(ref, "%d/%m/%Y %H:%M")
                elegivel = ativo and (datetime.now() - dt).days >= 7
            except Exception:
                pass

            sub = f"Postado {data_str}"
            if renovado:
                sub += f"  ·  Renovado {renovado}"
            if elegivel:
                sub += "  ·  ⚡ Pronto p/ renovar"

            ctk.CTkLabel(info, text=sub, anchor="w",
                          font=F(10),
                          text_color=AMBER if elegivel else TXT_MUTED
                          ).pack(anchor="w", pady=(2, 0))

            url = post.get('url_anuncio', '')
            if url and ativo:
                ctk.CTkLabel(info, text=url[:60], anchor="w",
                              font=F(9),
                              text_color=TXT_LINK).pack(anchor="w", pady=(2, 0))

            # Coluna direita: badge + botões
            right = ctk.CTkFrame(card, fg_color="transparent")
            right.pack(side="right", padx=12, pady=10)

            # Badge de status
            st_text  = post.get('status', '—')
            st_color = GREEN if ativo else (TXT_MUTED if removido else AMBER)
            pill(right, st_text, st_color).pack(anchor="e", pady=(0, 6))

            if ativo:
                if elegivel:
                    ctk.CTkButton(right, text="⏫  Renovar", width=96, height=28,
                                   corner_radius=RADIUS_SM,
                                   fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                   font=F(10.5, "bold"), text_color="white",
                                   command=lambda pid=post['id']: self.iniciar_renovacao_unico(pid)
                                   ).pack(pady=(0, 4))
                ctk.CTkButton(right, text="🗑  Remover", width=96, height=28,
                               corner_radius=RADIUS_SM,
                               fg_color="transparent", hover_color=RED,
                               border_width=1, border_color=RED,
                               font=F(10.5), text_color=RED,
                               command=lambda pid=post['id'], t=titulo: self.confirmar_remover(pid, t)
                               ).pack()

            self.anuncio_rows.append(card)

    def confirmar_remover(self, postagem_id, titulo):
        # CORREÇÃO: faltava essa checagem aqui (já existia em
        # iniciar_automacao/iniciar_verificacao_anuncios). Sem ela, dava
        # para disparar uma remoção enquanto outra operação (postagem,
        # renovação, verificação) já estava usando o navegador/self.running.
        if self.running:
            ui_aviso(self, "Aguarde", "Já existe uma operação em andamento.", tipo="aviso")
            return
        if ui_confirm(
            self, "Remover anúncio",
            f"Remover o anúncio de '{titulo}' do Facebook Marketplace?\n\n"
            "O bot vai acessar o anúncio e excluí-lo automaticamente.",
            texto_confirmar="Remover", perigo=True
        ):
            self._capturar_config_automacao()
            threading.Thread(target=self._run_remover, args=(postagem_id,), daemon=True).start()

    # ════════════════════════════════════════════════════════════════════
    # ABA MÉTRICAS — renderização
    # ════════════════════════════════════════════════════════════════════
    def renderizar_metricas(self):
        for w in getattr(self, 'metrica_rows', []):
            w.destroy()
        self.metrica_rows = []

        postagens = db_get_postagens_ativas()
        if not postagens:
            state = empty_state(self.scroll_metricas, "📊", "Nenhum anúncio ativo pra medir",
                                 "As métricas de cliques, views e mensagens aparecem aqui\nassim que houver anúncios ativos.")
            self.metrica_rows.append(state)
            return

        for post in postagens:
            met  = db_get_ultima_metrica(post['id'])
            hist = db_get_historico_metricas(post['id'])

            cliques = met['cliques']       if met else 0
            views   = met['visualizacoes'] if met else 0
            msgs    = met['mensagens']     if met else 0

            card = elevated_card(self.scroll_metricas)
            card.pack(fill="x", pady=4, padx=2)

            # Topo do card
            top = ctk.CTkFrame(card, fg_color=BG_HEADER, corner_radius=RADIUS_MD)
            top.pack(fill="x", padx=1, pady=(1, 0))

            titulo = post.get('titulo', f"Produto #{post['produto_id']}")
            ctk.CTkLabel(top, text=titulo[:42], anchor="w",
                          font=F(11.5, "bold"),
                          text_color=TXT_PRIMARY).pack(side="left", padx=14, pady=8)

            data_coleta = met['data_coleta'] if met else "Nunca"
            ctk.CTkLabel(top, text=f"Coletado: {data_coleta}",
                          font=F(9), text_color=TXT_MUTED).pack(side="right", padx=14)

            # Métricas em pills
            nums = ctk.CTkFrame(card, fg_color="transparent")
            nums.pack(fill="x", padx=12, pady=10)

            pill(nums, f"👆 {cliques:,} cliques", ACCENT).pack(side="left", padx=(0, 6))
            pill(nums, f"👁 {views:,} views",    PURPLE).pack(side="left", padx=(0, 6))
            pill(nums, f"💬 {msgs:,} msgs",      GREEN).pack(side="left", padx=(0, 6))

            # Delta em relação à coleta anterior
            if len(hist) >= 2:
                prev = hist[1]
                dc = cliques - prev['cliques']
                dv = views   - prev['visualizacoes']
                delta_cor = GREEN if dc >= 0 else RED
                ctk.CTkLabel(nums,
                              text=f"Δ {dc:+d} cl / {dv:+d} vw",
                              font=F(10), text_color=delta_cor
                              ).pack(side="left", padx=4)

            # Mini-histórico
            if len(hist) > 1:
                resumo = "  ·  ".join(
                    f"{h['data_coleta'][:5]}  {h['cliques']}cl / {h['visualizacoes']}vw"
                    for h in reversed(hist[:5])
                )
                ctk.CTkLabel(card, text=resumo,
                              font=F(9), text_color=TXT_MUTED,
                              anchor="w").pack(anchor="w", padx=14, pady=(0, 10))

            self.metrica_rows.append(card)

    # ════════════════════════════════════════════════════════════════════
    # AGENDAMENTOS
    # ════════════════════════════════════════════════════════════════════
    DIAS_SEMANA_NOMES = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]

    def _descrever_quando_agendamento(self, ag):
        """Texto amigável do tipo/horário + cálculo da próxima execução."""
        hora = ag["hora"]
        if ag["tipo"] == "unico":
            try:
                dt_alvo = datetime.strptime(f"{ag['data']} {hora}", "%Y-%m-%d %H:%M")
            except Exception:
                return f"📅 Data inválida às {hora}", "—"
            quando_txt = f"📅 Único: {dt_alvo.strftime('%d/%m/%Y')} às {hora}"
            if ag.get("ultima_execucao"):
                prox_txt = f"Já executado em {ag['ultima_execucao']}"
            elif dt_alvo < datetime.now():
                prox_txt = "Atrasado — será executado assim que o app checar de novo"
            else:
                prox_txt = f"Próxima execução: {dt_alvo.strftime('%d/%m/%Y às %H:%M')}"
            return quando_txt, prox_txt

        # recorrente
        dias_idx = [int(d) for d in (ag.get("dias_semana") or "").split(",") if d != ""]
        dias_nomes = ", ".join(self.DIAS_SEMANA_NOMES[i] for i in sorted(dias_idx))
        quando_txt = f"🔁 Toda(o) {dias_nomes} às {hora}" if dias_nomes else f"🔁 (nenhum dia marcado) às {hora}"

        prox_txt = "—"
        if dias_idx:
            agora = datetime.now()
            hh, mm = map(int, hora.split(":"))
            for delta in range(8):  # procura no máximo 1 semana à frente
                candidato = agora + timedelta(days=delta)
                if candidato.weekday() in dias_idx:
                    candidato_dt = candidato.replace(hour=hh, minute=mm, second=0, microsecond=0)
                    if candidato_dt > agora:
                        prox_txt = f"Próxima execução: {candidato_dt.strftime('%d/%m/%Y às %H:%M')}"
                        break
        return quando_txt, prox_txt

    def _descrever_selecao_agendamento(self, ag):
        if ag["selecao"] == "pendentes":
            if ag.get("limite_produtos"):
                return f"📦 Produtos pendentes (máx. {ag['limite_produtos']} por execução)"
            return "📦 Todos os produtos pendentes no momento"
        ids = json.loads(ag["produtos_ids"]) if ag.get("produtos_ids") else []
        return f"📦 {len(ids)} produto(s) específico(s) selecionado(s)"

    def renderizar_lista_agenda(self):
        for w in getattr(self, "agenda_rows", []):
            w.destroy()
        self.agenda_rows = []

        agendamentos = db_agendamento_listar()
        if not agendamentos:
            state = empty_state(self.scroll_agenda, "⏰", "Nenhum agendamento criado ainda",
                                 "Clique em \"➕ Novo Agendamento\" para programar postagens\n"
                                 "automáticas em dias e horários fixos.")
            self.agenda_rows.append(state)
            return

        for ag in agendamentos:
            ativo = bool(ag["ativo"])
            quando_txt, prox_txt = self._descrever_quando_agendamento(ag)
            selecao_txt = self._descrever_selecao_agendamento(ag)

            card = elevated_card(self.scroll_agenda, fg_color=BG_CARD if ativo else BG_CARD_ALT)
            card.pack(fill="x", pady=4, padx=2)

            ctk.CTkFrame(card, fg_color=ACCENT if ativo else TXT_FAINT, width=4, corner_radius=0
                         ).pack(side="left", fill="y", padx=(0, 12), pady=1)

            info = ctk.CTkFrame(card, fg_color="transparent")
            info.pack(side="left", fill="x", expand=True, pady=10)

            topo = ctk.CTkFrame(info, fg_color="transparent")
            topo.pack(anchor="w", fill="x")
            ctk.CTkLabel(topo, text=ag["nome"] or f"Agendamento #{ag['id']}", anchor="w",
                          font=F(12.5, "bold"),
                          text_color=TXT_PRIMARY if ativo else TXT_MUTED).pack(side="left")
            pill(topo, "Ativo" if ativo else "Pausado",
                 GREEN if ativo else TXT_MUTED).pack(side="left", padx=(8, 0))

            ctk.CTkLabel(info, text=quando_txt, anchor="w", font=F(11),
                          text_color=TXT_PRIMARY if ativo else TXT_MUTED
                          ).pack(anchor="w", pady=(4, 0))
            ctk.CTkLabel(info, text=selecao_txt, anchor="w", font=F(10),
                          text_color=TXT_MUTED).pack(anchor="w", pady=(2, 0))
            ctk.CTkLabel(info, text=prox_txt, anchor="w", font=F(9.5),
                          text_color=AMBER if ativo else TXT_FAINT
                          ).pack(anchor="w", pady=(2, 0))

            acoes = ctk.CTkFrame(card, fg_color="transparent")
            acoes.pack(side="right", padx=12, pady=10)

            ctk.CTkButton(acoes, text=("⏸  Pausar" if ativo else "▶️  Ativar"),
                           width=90, height=26, corner_radius=RADIUS_SM,
                           fg_color=BG_INPUT, hover_color=BORDER,
                           font=F(10), text_color=TXT_PRIMARY,
                           command=lambda aid=ag["id"]: self._toggle_agendamento(aid)
                           ).pack(fill="x", pady=(0, 4))
            ctk.CTkButton(acoes, text="🚀  Rodar agora", width=90, height=26,
                           corner_radius=RADIUS_SM,
                           fg_color=GREEN, hover_color=GREEN_HOVER,
                           font=F(10), text_color=BG_BASE,
                           command=lambda aid=ag["id"]: self._rodar_agendamento_agora(aid)
                           ).pack(fill="x", pady=(0, 4))
            linha_btn = ctk.CTkFrame(acoes, fg_color="transparent")
            linha_btn.pack(fill="x")
            ctk.CTkButton(linha_btn, text="✎", width=42, height=26,
                           corner_radius=RADIUS_SM,
                           fg_color=BG_INPUT, hover_color=BORDER,
                           font=F(10.5), text_color=TXT_PRIMARY,
                           command=lambda aid=ag["id"]: self.abrir_form_agendamento(aid)
                           ).pack(side="left", padx=(0, 4))
            ctk.CTkButton(linha_btn, text="🗑", width=42, height=26,
                           corner_radius=RADIUS_SM,
                           fg_color="transparent", hover_color=RED,
                           border_width=1, border_color=RED,
                           font=F(10.5), text_color=RED,
                           command=lambda aid=ag["id"], nome=ag["nome"]: self._excluir_agendamento(aid, nome)
                           ).pack(side="left")

            self.agenda_rows.append(card)

    def _toggle_agendamento(self, aid):
        db_agendamento_toggle_ativo(aid)
        self.renderizar_lista_agenda()

    def _excluir_agendamento(self, aid, nome):
        if ui_confirm(self, "Excluir agendamento",
                      f"Excluir o agendamento '{nome or aid}'?",
                      texto_confirmar="Excluir", perigo=True):
            db_agendamento_excluir(aid)
            self.renderizar_lista_agenda()

    def _rodar_agendamento_agora(self, aid):
        agendamentos = {a["id"]: a for a in db_agendamento_listar()}
        ag = agendamentos.get(aid)
        if not ag:
            return
        if not ui_confirm(self, "Rodar agendamento agora",
                          "Isso vai iniciar a postagem imediatamente, "
                          "usando a seleção de produtos configurada neste agendamento.",
                          texto_confirmar="Rodar agora"):
            return
        self._disparar_agendamento(ag, manual=True)

    def abrir_form_agendamento(self, aid=None):
        agendamentos = {a["id"]: a for a in db_agendamento_listar()}
        ag = agendamentos.get(aid) if aid else None
        is_edit = ag is not None

        win = ctk.CTkToplevel(self)
        win.title("✏️ Editar Agendamento" if is_edit else "➕ Novo Agendamento")
        win.geometry("520x680")
        win.configure(fg_color=BG_BASE)
        win.attributes("-topmost", True)
        win.grab_set()
        win.resizable(True, True)

        scroll = ctk.CTkScrollableFrame(win, fg_color=BG_BASE,
                                         scrollbar_button_color=BORDER,
                                         scrollbar_button_hover_color=ACCENT)
        scroll.pack(fill="both", expand=True, padx=16, pady=16)

        def campo_label(texto):
            ctk.CTkLabel(scroll, text=texto, font=F(11, "bold"),
                         text_color=TXT_PRIMARY).pack(anchor="w", pady=(12, 4))

        # ── Nome ─────────────────────────────────────────────────────────
        campo_label("Nome do agendamento (opcional)")
        e_nome = ctk.CTkEntry(scroll, height=32, fg_color=BG_INPUT, border_color=BORDER, font=F(11))
        e_nome.pack(fill="x")
        if ag:
            e_nome.insert(0, ag["nome"] or "")

        # ── Tipo ─────────────────────────────────────────────────────────
        campo_label("Quando executar")
        var_tipo = ctk.StringVar(value=(ag["tipo"] if ag else "recorrente"))
        seg_tipo = ctk.CTkSegmentedButton(
            scroll, values=["recorrente", "unico"], variable=var_tipo,
            fg_color=BG_INPUT, selected_color=ACCENT, selected_hover_color=ACCENT_HOVER,
            unselected_color=BG_INPUT, font=F(11),
        )
        seg_tipo.pack(fill="x", pady=(0, 8))

        frame_recorrente = ctk.CTkFrame(scroll, fg_color="transparent")
        frame_unico = ctk.CTkFrame(scroll, fg_color="transparent")

        # dias da semana (recorrente)
        ctk.CTkLabel(frame_recorrente, text="Repetir em quais dias:",
                     font=F(10.5), text_color=TXT_MUTED).pack(anchor="w", pady=(0, 6))
        dias_marcados = set()
        if ag and ag["tipo"] == "recorrente" and ag.get("dias_semana"):
            dias_marcados = {int(d) for d in ag["dias_semana"].split(",") if d != ""}
        dias_vars = []
        linha_dias = ctk.CTkFrame(frame_recorrente, fg_color="transparent")
        linha_dias.pack(fill="x")
        for i, nome_dia in enumerate(self.DIAS_SEMANA_NOMES):
            v = ctk.BooleanVar(value=(i in dias_marcados))
            dias_vars.append(v)
            ctk.CTkCheckBox(linha_dias, text=nome_dia, variable=v, width=1,
                             font=F(10), text_color=TXT_PRIMARY,
                             fg_color=ACCENT, hover_color=ACCENT_HOVER,
                             checkmark_color=BG_BASE, border_color=BORDER
                             ).pack(side="left", padx=(0, 8))

        # data única
        ctk.CTkLabel(frame_unico, text="Data (DD/MM/AAAA):",
                     font=F(10.5), text_color=TXT_MUTED).pack(anchor="w", pady=(0, 4))
        e_data = ctk.CTkEntry(frame_unico, height=32, fg_color=BG_INPUT,
                               border_color=BORDER, font=F(11),
                               placeholder_text="20/07/2026")
        e_data.pack(fill="x")
        if ag and ag["tipo"] == "unico" and ag.get("data"):
            try:
                e_data.insert(0, datetime.strptime(ag["data"], "%Y-%m-%d").strftime("%d/%m/%Y"))
            except Exception:
                pass

        def _atualizar_visibilidade_tipo(*_a):
            if var_tipo.get() == "recorrente":
                frame_unico.pack_forget()
                frame_recorrente.pack(fill="x", pady=(0, 4))
            else:
                frame_recorrente.pack_forget()
                frame_unico.pack(fill="x", pady=(0, 4))
        var_tipo.trace_add("write", _atualizar_visibilidade_tipo)
        _atualizar_visibilidade_tipo()

        # ── Hora ─────────────────────────────────────────────────────────
        campo_label("Horário (HH:MM)")
        e_hora = ctk.CTkEntry(scroll, height=32, fg_color=BG_INPUT, border_color=BORDER,
                               font=F(11), placeholder_text="09:00")
        e_hora.pack(fill="x")
        e_hora.insert(0, ag["hora"] if ag else "09:00")

        # ── Seleção de produtos ──────────────────────────────────────────
        campo_label("Quais produtos postar")
        var_selecao = ctk.StringVar(value=(ag["selecao"] if ag else "pendentes"))
        seg_selecao = ctk.CTkSegmentedButton(
            scroll, values=["pendentes", "ids"], variable=var_selecao,
            fg_color=BG_INPUT, selected_color=ACCENT, selected_hover_color=ACCENT_HOVER,
            unselected_color=BG_INPUT, font=F(11),
        )
        seg_selecao.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(scroll,
                     text="\"pendentes\" = tudo que ainda não foi postado, no momento da execução.\n"
                          "\"ids\" = você escolhe agora quais produtos, sempre os mesmos.",
                     font=F(9), text_color=TXT_FAINT, justify="left").pack(anchor="w", pady=(0, 8))

        frame_limite = ctk.CTkFrame(scroll, fg_color="transparent")
        ctk.CTkLabel(frame_limite, text="Limite de produtos por execução (opcional):",
                     font=F(10), text_color=TXT_MUTED).pack(anchor="w", pady=(0, 4))
        e_limite = ctk.CTkEntry(frame_limite, height=30, fg_color=BG_INPUT,
                                 border_color=BORDER, font=F(11), width=100,
                                 placeholder_text="sem limite")
        e_limite.pack(anchor="w")
        if ag and ag.get("limite_produtos"):
            e_limite.insert(0, str(ag["limite_produtos"]))

        frame_ids = ctk.CTkFrame(scroll, fg_color="transparent")
        todos_produtos = db_get_all()
        ids_marcados = set()
        if ag and ag["selecao"] == "ids" and ag.get("produtos_ids"):
            ids_marcados = set(json.loads(ag["produtos_ids"]))
        produto_vars_form = {}
        lista_produtos_frame = ctk.CTkScrollableFrame(
            frame_ids, height=180, fg_color=BG_INPUT, corner_radius=RADIUS_SM)
        lista_produtos_frame.pack(fill="x")
        if not todos_produtos:
            ctk.CTkLabel(lista_produtos_frame, text="Nenhum produto cadastrado ainda.",
                         font=F(10), text_color=TXT_MUTED).pack(pady=10)
        for p in todos_produtos:
            v = ctk.BooleanVar(value=(p["id"] in ids_marcados))
            produto_vars_form[p["id"]] = v
            ctk.CTkCheckBox(lista_produtos_frame, text=f"{p['titulo'][:38]}  ·  R$ {p['preco']}",
                             variable=v, font=F(10), text_color=TXT_PRIMARY,
                             fg_color=ACCENT, hover_color=ACCENT_HOVER,
                             checkmark_color=BG_BASE, border_color=BORDER
                             ).pack(anchor="w", pady=2, padx=4)

        def _atualizar_visibilidade_selecao(*_a):
            if var_selecao.get() == "pendentes":
                frame_ids.pack_forget()
                frame_limite.pack(fill="x", pady=(0, 4))
            else:
                frame_limite.pack_forget()
                frame_ids.pack(fill="x", pady=(0, 4))
        var_selecao.trace_add("write", _atualizar_visibilidade_selecao)
        _atualizar_visibilidade_selecao()

        # ── Salvar / cancelar ────────────────────────────────────────────
        erro_lbl = ctk.CTkLabel(scroll, text="", font=F(10), text_color=RED,
                                 wraplength=460, justify="left")
        erro_lbl.pack(anchor="w", pady=(10, 0))

        def salvar():
            nome = e_nome.get().strip()
            tipo = var_tipo.get()
            hora = e_hora.get().strip()

            if not re.match(r"^([01]\d|2[0-3]):([0-5]\d)$", hora):
                erro_lbl.configure(text="⚠️ Horário inválido. Use o formato HH:MM (ex.: 09:00).")
                return

            dados = {"nome": nome, "tipo": tipo, "hora": hora}

            if tipo == "unico":
                data_raw = e_data.get().strip()
                try:
                    dt = datetime.strptime(data_raw, "%d/%m/%Y")
                except Exception:
                    erro_lbl.configure(text="⚠️ Data inválida. Use o formato DD/MM/AAAA.")
                    return
                dados["data"] = dt.strftime("%Y-%m-%d")
                dados["dias_semana"] = None
            else:
                idxs = [i for i, v in enumerate(dias_vars) if v.get()]
                if not idxs:
                    erro_lbl.configure(text="⚠️ Marque ao menos um dia da semana.")
                    return
                dados["dias_semana"] = ",".join(str(i) for i in idxs)
                dados["data"] = None

            selecao = var_selecao.get()
            dados["selecao"] = selecao
            if selecao == "pendentes":
                limite_raw = e_limite.get().strip()
                if limite_raw:
                    if not limite_raw.isdigit() or int(limite_raw) <= 0:
                        erro_lbl.configure(text="⚠️ Limite deve ser um número maior que zero.")
                        return
                    dados["limite_produtos"] = int(limite_raw)
                else:
                    dados["limite_produtos"] = None
                dados["produtos_ids"] = None
            else:
                ids_sel = [pid for pid, v in produto_vars_form.items() if v.get()]
                if not ids_sel:
                    erro_lbl.configure(text="⚠️ Selecione ao menos um produto.")
                    return
                dados["produtos_ids"] = ids_sel
                dados["limite_produtos"] = None

            if is_edit:
                db_agendamento_atualizar(ag["id"], dados)
            else:
                db_agendamento_criar(dados)
            win.destroy()
            self.renderizar_lista_agenda()

        botoes = ctk.CTkFrame(scroll, fg_color="transparent")
        botoes.pack(fill="x", pady=(14, 0))
        ctk.CTkButton(botoes, text="💾 Salvar", command=salvar,
                       height=38, corner_radius=RADIUS_SM,
                       fg_color=ACCENT, hover_color=ACCENT_HOVER,
                       font=F(12, "bold"), text_color=BG_BASE
                       ).pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(botoes, text="Cancelar", command=win.destroy,
                       height=38, corner_radius=RADIUS_SM,
                       fg_color="transparent", hover_color=BG_CARD,
                       border_width=1, border_color=BORDER,
                       font=F(12), text_color=TXT_MUTED
                       ).pack(side="left", fill="x", expand=True, padx=(6, 0))

    # ── Motor do agendador (roda em background) ─────────────────────────
    def _iniciar_agendador_background(self):
        def loop():
            while True:
                time.sleep(30)
                try:
                    self._checar_agendamentos()
                except Exception as e:
                    self.log_erro("Erro no agendador", e, icone="⚠️")
        threading.Thread(target=loop, daemon=True).start()

    def _checar_agendamentos(self):
        agora = datetime.now()
        janela_atual = agora.strftime("%H:%M")

        for ag in db_agendamento_listar():
            if not ag["ativo"]:
                continue
            try:
                if ag["tipo"] == "unico":
                    if ag.get("ultima_execucao"):
                        continue
                    alvo = datetime.strptime(f"{ag['data']} {ag['hora']}", "%Y-%m-%d %H:%M")
                    deve_rodar = agora >= alvo
                else:
                    dias_idx = {int(d) for d in (ag.get("dias_semana") or "").split(",") if d != ""}
                    ja_rodou_hoje = (ag.get("ultima_execucao") or "").startswith(
                        agora.strftime("%d/%m/%Y"))
                    deve_rodar = (agora.weekday() in dias_idx
                                  and ag["hora"] == janela_atual
                                  and not ja_rodou_hoje)
            except Exception:
                continue

            if deve_rodar:
                if self.running:
                    self.log(f"⏰ Agendamento '{ag['nome'] or ag['id']}' venceu, mas já há uma "
                             "automação em andamento — será tentado de novo no próximo check.")
                    continue
                self.after(0, lambda a=ag: self._disparar_agendamento(a))

    def _disparar_agendamento(self, ag, manual=False):
        if self.running:
            if manual:
                ui_aviso(self, "Automação em andamento",
                         "Já existe uma operação em andamento. Tente de novo em instantes.",
                         tipo="aviso")
            else:
                self.log(f"⏰ Agendamento '{ag['nome'] or ag['id']}' venceu, mas o app "
                         "estava ocupado — será tentado de novo no próximo check.")
            return

        if ag["selecao"] == "pendentes":
            pendentes = [p for p in db_get_all() if (p.get("status") or "Pendente") != "Postado"]
            ids = [p["id"] for p in pendentes]
            if ag.get("limite_produtos"):
                ids = ids[:ag["limite_produtos"]]
        else:
            ids_salvos = json.loads(ag["produtos_ids"]) if ag.get("produtos_ids") else []
            existentes = {p["id"] for p in db_get_all()}
            ids = [pid for pid in ids_salvos if pid in existentes]

        if not ids:
            self.log(f"⏰ Agendamento '{ag['nome'] or ag['id']}' executado, mas não há "
                     "produtos pendentes/válidos pra postar agora.")
            db_agendamento_marcar_executado(ag["id"], datetime.now().strftime("%d/%m/%Y %H:%M"))
            self.renderizar_lista_agenda()
            return

        self.log(f"\n⏰ {'Execução manual' if manual else 'Agendamento disparado'}: "
                 f"'{ag['nome'] or ag['id']}' — {len(ids)} produto(s)")
        self._capturar_config_automacao()
        self.running = True
        self.dry_run = self.var_dry_run.get()
        self.btn_start.configure(state="disabled")
        db_agendamento_marcar_executado(ag["id"], datetime.now().strftime("%d/%m/%Y %H:%M"))
        self.renderizar_lista_agenda()
        threading.Thread(target=self.run_logic, args=(ids,), daemon=True).start()

    # ════════════════════════════════════════════════════════════════════
    # FORMULÁRIO DE PRODUTO (criar / editar)
    # ════════════════════════════════════════════════════════════════════
    def abrir_form_produto(self, pid=None):
        is_edit = pid is not None
        prod    = db_get_by_id(pid) if is_edit else None

        win = ctk.CTkToplevel(self)
        win.title("✏️ Editar Produto" if is_edit else "➕ Novo Produto")
        win.geometry("600x820")
        win.configure(fg_color=BG_BASE)
        win.attributes("-topmost", True)
        win.grab_set()
        win.resizable(True, True)

        scroll = ctk.CTkScrollableFrame(win, fg_color=BG_BASE,
                                         scrollbar_button_color=BORDER,
                                         scrollbar_button_hover_color=ACCENT)
        scroll.pack(fill="both", expand=True, padx=0, pady=0)

        # ── helpers de layout ────────────────────────────────────────────
        def section(text):
            """Cabeçalho de seção com linha separadora."""
            f = ctk.CTkFrame(scroll, fg_color=BG_HEADER, corner_radius=6)
            f.pack(fill="x", padx=12, pady=(14, 4))
            ctk.CTkLabel(f, text=text,
                          font=ctk.CTkFont(size=10, weight="bold"),
                          text_color=TXT_MUTED).pack(side="left", padx=10, pady=5)

        def lbl(text, required=False):
            txt = text + (" *" if required else "")
            ctk.CTkLabel(scroll, text=txt,
                          font=ctk.CTkFont(size=11, weight="bold"),
                          text_color=TXT_PRIMARY, anchor="w").pack(fill="x", padx=14, pady=(8, 1))

        def hint(text):
            ctk.CTkLabel(scroll, text=text,
                          font=ctk.CTkFont(size=9), text_color=TXT_MUTED,
                          anchor="w", justify="left").pack(fill="x", padx=14, pady=(0, 2))

        def styled_entry(height=None):
            kw = dict(fg_color=BG_INPUT, border_color=BORDER,
                       text_color=TXT_PRIMARY, font=ctk.CTkFont(size=11))
            if height:
                return ctk.CTkTextbox(scroll, height=height, **{k: v for k, v in kw.items()
                                                                  if k != 'textvariable'})
            return ctk.CTkEntry(scroll, **kw)

        # ════════════════════════════════════════════════════════════════
        # SEÇÃO: INFORMAÇÕES BÁSICAS
        # ════════════════════════════════════════════════════════════════
        section("📋  INFORMAÇÕES BÁSICAS")

        lbl("Preço (R$)", required=True)
        e_preco = ctk.CTkEntry(scroll, width=160, fg_color=BG_INPUT,
                                border_color=BORDER, text_color=TXT_PRIMARY,
                                font=ctk.CTkFont(size=11))
        e_preco.pack(anchor="w", padx=14)
        if prod: e_preco.insert(0, str(prod['preco']))

        lbl("Categoria")
        var_cat = ctk.StringVar(value=prod['categoria'] if prod and prod.get('categoria') else CATEGORIAS[0])
        ctk.CTkOptionMenu(scroll, variable=var_cat, values=CATEGORIAS, width=240,
                           fg_color=BG_INPUT, button_color=ACCENT,
                           button_hover_color=ACCENT_HOVER,
                           dropdown_fg_color=BG_CARD,
                           text_color=TXT_PRIMARY,
                           font=ctk.CTkFont(size=11)).pack(anchor="w", padx=14)

        lbl("Condição / Estado")
        var_cond = ctk.StringVar(value=prod['condicao'] if prod and prod.get('condicao') else CONDICOES[0])
        ctk.CTkOptionMenu(scroll, variable=var_cond, values=CONDICOES, width=240,
                           fg_color=BG_INPUT, button_color=ACCENT,
                           button_hover_color=ACCENT_HOVER,
                           dropdown_fg_color=BG_CARD,
                           text_color=TXT_PRIMARY,
                           font=ctk.CTkFont(size=11)).pack(anchor="w", padx=14)

        # ════════════════════════════════════════════════════════════════
        # SEÇÃO: VARIAÇÕES DE TÍTULO
        # ════════════════════════════════════════════════════════════════
        section("🔀  TÍTULOS")
        hint("Só 1 título já é suficiente. Se quiser, adicione 2 ou 3 títulos "
             "diferentes para o mesmo produto (opcional) — o bot vai alternar "
             "entre eles a cada nova postagem, sem repetir o mesmo duas vezes seguidas.")

        # Carrega variações existentes
        titulos_iniciais = _parse_variacoes(
            prod.get('titulos_json') if prod else None,
            prod['titulo'] if prod else ""
        )

        titulo_entries = []   # lista de CTkEntry

        frame_titulos = ctk.CTkFrame(scroll, fg_color="transparent")
        frame_titulos.pack(fill="x", padx=14, pady=(4, 0))

        def _add_titulo_entry(valor=""):
            idx = len(titulo_entries)
            row = ctk.CTkFrame(frame_titulos, fg_color="transparent")
            row.pack(fill="x", pady=2)

            badge = ctk.CTkLabel(row, text=f"#{idx+1}",
                                  width=28, font=ctk.CTkFont(size=10, weight="bold"),
                                  text_color=ACCENT, fg_color=BG_SIDEBAR,
                                  corner_radius=4)
            badge.pack(side="left", padx=(0, 6))

            ent = ctk.CTkEntry(row, fg_color=BG_INPUT, border_color=BORDER,
                                text_color=TXT_PRIMARY, font=ctk.CTkFont(size=11))
            ent.pack(side="left", fill="x", expand=True)
            if valor:
                ent.insert(0, valor)
            titulo_entries.append(ent)

            if idx > 0:
                def _rm(r=row, e=ent):
                    titulo_entries.remove(e)
                    r.destroy()
                    _renumerar_titulos()
                ctk.CTkButton(row, text="✕", width=26, height=26,
                               fg_color="transparent", hover_color=RED,
                               text_color=RED, border_width=1, border_color=RED,
                               font=ctk.CTkFont(size=10), command=_rm
                               ).pack(side="left", padx=(6, 0))

        def _renumerar_titulos():
            for i, e in enumerate(titulo_entries):
                # Atualiza o badge — cada row tem: badge, entry, [btn]
                row = e.master
                for child in row.winfo_children():
                    if isinstance(child, ctk.CTkLabel):
                        child.configure(text=f"#{i+1}")
                        break

        for t in titulos_iniciais:
            _add_titulo_entry(t)
        if not titulo_entries:
            _add_titulo_entry()

        ctk.CTkButton(scroll, text="＋  Adicionar outro título (opcional)",
                       fg_color="transparent", hover_color=BG_CARD,
                       border_width=1, border_color=ACCENT,
                       text_color=ACCENT, font=ctk.CTkFont(size=11),
                       height=30, command=_add_titulo_entry
                       ).pack(anchor="w", padx=14, pady=(6, 0))

        # ════════════════════════════════════════════════════════════════
        # SEÇÃO: VARIAÇÕES DE DESCRIÇÃO
        # ════════════════════════════════════════════════════════════════
        section("📝  DESCRIÇÕES  (alternadas junto com os títulos)")
        hint("Opcional. Deixe em branco para usar sempre a mesma descrição.")

        desc_iniciais = _parse_variacoes(
            prod.get('descricoes_json') if prod else None,
            prod.get('descricao', '') if prod else ""
        )

        desc_entries = []

        frame_descs = ctk.CTkFrame(scroll, fg_color="transparent")
        frame_descs.pack(fill="x", padx=14, pady=(4, 0))

        def _add_desc_entry(valor=""):
            idx = len(desc_entries)
            outer = ctk.CTkFrame(frame_descs, fg_color="transparent")
            outer.pack(fill="x", pady=2)

            top_row = ctk.CTkFrame(outer, fg_color="transparent")
            top_row.pack(fill="x")

            ctk.CTkLabel(top_row, text=f"#{idx+1}",
                          width=28, font=ctk.CTkFont(size=10, weight="bold"),
                          text_color=ACCENT, fg_color=BG_SIDEBAR,
                          corner_radius=4).pack(side="left", padx=(0, 6))

            tb = ctk.CTkTextbox(outer, height=80, fg_color=BG_INPUT,
                                  border_color=BORDER, text_color=TXT_PRIMARY,
                                  font=ctk.CTkFont(size=11))
            tb.pack(fill="x", pady=(2, 0))
            if valor:
                tb.insert("1.0", valor)
            desc_entries.append(tb)

            if idx > 0:
                def _rm(o=outer, t=tb):
                    desc_entries.remove(t)
                    o.destroy()
                ctk.CTkButton(top_row, text="✕", width=26, height=26,
                               fg_color="transparent", hover_color=RED,
                               text_color=RED, border_width=1, border_color=RED,
                               font=ctk.CTkFont(size=10), command=_rm
                               ).pack(side="right")

        for d in desc_iniciais:
            _add_desc_entry(d)
        if not desc_entries:
            _add_desc_entry()

        ctk.CTkButton(scroll, text="＋  Adicionar variação de descrição",
                       fg_color="transparent", hover_color=BG_CARD,
                       border_width=1, border_color=ACCENT,
                       text_color=ACCENT, font=ctk.CTkFont(size=11),
                       height=30, command=_add_desc_entry
                       ).pack(anchor="w", padx=14, pady=(6, 0))

        # ════════════════════════════════════════════════════════════════
        # SEÇÃO: TAGS
        # ════════════════════════════════════════════════════════════════
        section("🏷️  TAGS / ETIQUETAS  (separadas por vírgula)")
        hint("Opcional. Variações de tags também serão alternadas.")

        tags_iniciais = _parse_variacoes(
            prod.get('tags_json') if prod else None,
            prod.get('tags', '') if prod else ""
        )

        tags_entries = []
        frame_tags = ctk.CTkFrame(scroll, fg_color="transparent")
        frame_tags.pack(fill="x", padx=14, pady=(4, 0))

        def _add_tag_entry(valor=""):
            idx = len(tags_entries)
            row = ctk.CTkFrame(frame_tags, fg_color="transparent")
            row.pack(fill="x", pady=2)
            ctk.CTkLabel(row, text=f"#{idx+1}", width=28,
                          font=ctk.CTkFont(size=10, weight="bold"),
                          text_color=ACCENT, fg_color=BG_SIDEBAR,
                          corner_radius=4).pack(side="left", padx=(0, 6))
            ent = ctk.CTkEntry(row, fg_color=BG_INPUT, border_color=BORDER,
                                text_color=TXT_PRIMARY, font=ctk.CTkFont(size=11))
            ent.pack(side="left", fill="x", expand=True)
            if valor:
                ent.insert(0, valor)
            tags_entries.append(ent)
            if idx > 0:
                def _rm(r=row, e=ent):
                    tags_entries.remove(e)
                    r.destroy()
                ctk.CTkButton(row, text="✕", width=26, height=26,
                               fg_color="transparent", hover_color=RED,
                               text_color=RED, border_width=1, border_color=RED,
                               font=ctk.CTkFont(size=10), command=_rm
                               ).pack(side="left", padx=(6, 0))

        for t in tags_iniciais:
            _add_tag_entry(t)
        if not tags_entries:
            _add_tag_entry()

        ctk.CTkButton(scroll, text="＋  Adicionar variação de tags",
                       fg_color="transparent", hover_color=BG_CARD,
                       border_width=1, border_color=ACCENT,
                       text_color=ACCENT, font=ctk.CTkFont(size=11),
                       height=30, command=_add_tag_entry
                       ).pack(anchor="w", padx=14, pady=(6, 0))

        # ════════════════════════════════════════════════════════════════
        # SEÇÃO: PASTA DE FOTOS
        # ════════════════════════════════════════════════════════════════
        section("📁  FOTOS")

        pasta_frame = ctk.CTkFrame(scroll, fg_color="transparent")
        pasta_frame.pack(fill="x", padx=14, pady=(6, 0))
        var_pasta = ctk.StringVar(value=prod['pasta_fotos'] if prod and prod.get('pasta_fotos') else "")
        e_pasta = ctk.CTkEntry(pasta_frame, textvariable=var_pasta,
                                fg_color=BG_INPUT, border_color=BORDER,
                                text_color=TXT_PRIMARY, font=ctk.CTkFont(size=11))
        e_pasta.pack(side="left", fill="x", expand=True)

        def escolher_pasta():
            caminho = filedialog.askdirectory(title="Selecione a pasta com as fotos deste produto")
            if caminho:
                var_pasta.set(caminho)

        ctk.CTkButton(pasta_frame, text="📁", width=36, height=32,
                       fg_color=BG_INPUT, hover_color=BORDER,
                       command=escolher_pasta).pack(side="left", padx=(6, 0))

        fotos_info_frame = ctk.CTkFrame(scroll, fg_color="transparent")
        fotos_info_frame.pack(fill="x", padx=14, pady=(3, 0))

        lbl_fotos_info = ctk.CTkLabel(fotos_info_frame, text="",
                                       font=ctk.CTkFont(size=10), text_color=TXT_MUTED)
        lbl_fotos_info.pack(side="left", fill="x", expand=True)

        def resetar_fotos_deste_produto():
            if not pid:
                ui_aviso(win, "Aviso", "Salve o produto antes de resetar as fotos usadas.", tipo="aviso")
                return
            if not ui_confirm(
                win, "Resetar fotos usadas",
                "Isso vai liberar todas as fotos já usadas deste produto,\n"
                "permitindo que sejam reutilizadas em novos anúncios.\n\n"
                "Os anúncios/postagens ativos não serão apagados.",
                texto_confirmar="Resetar"
            ):
                return
            qtd = db_resetar_fotos_usadas(pid)
            atualizar_info_fotos()
            ui_aviso(win, "Fotos resetadas",
                     f"Fotos liberadas com sucesso ({qtd} postagem(ns) atualizadas).", tipo="sucesso")

        btn_reset_fotos = ctk.CTkButton(fotos_info_frame, text="♻️ Resetar fotos usadas",
                                         width=170, height=26,
                                         fg_color="transparent", hover_color=BG_CARD,
                                         border_width=1, border_color=ACCENT,
                                         text_color=ACCENT, font=ctk.CTkFont(size=10),
                                         command=resetar_fotos_deste_produto)
        btn_reset_fotos.pack(side="right", padx=(6, 0))

        def atualizar_info_fotos(*_):
            n_total     = self._contar_fotos(var_pasta.get())
            n_usadas    = len(db_get_fotos_ja_usadas(pid)) if pid else 0
            disponiveis = max(0, n_total - n_usadas)
            if var_pasta.get():
                lbl_fotos_info.configure(
                    text=f"📷 {n_total} foto(s) na pasta — {disponiveis} disponíveis (não usadas)")
            else:
                lbl_fotos_info.configure(text="Escolha uma pasta exclusiva deste produto.")

        var_pasta.trace_add("write", atualizar_info_fotos)
        atualizar_info_fotos()

        # ── Miniaturas das fotos ───────────────────────────────────────────
        # Deixa visualmente óbvio pro usuário leigo que a pasta escolhida é
        # a certa, sem precisar confiar só no caminho de texto — evita o
        # erro clássico de apontar pra pasta errada e só descobrir depois
        # que o anúncio já foi publicado sem foto nenhuma.
        thumbs_scroll = ctk.CTkScrollableFrame(
            scroll, fg_color=BG_INPUT, corner_radius=RADIUS_SM,
            height=78, orientation="horizontal"
        )
        thumbs_scroll.pack(fill="x", padx=14, pady=(6, 0))
        self._thumb_refs_form = []  # mantém referência viva das CTkImage (senão o GC apaga)

        def atualizar_miniaturas(*_):
            for w in thumbs_scroll.winfo_children():
                w.destroy()
            self._thumb_refs_form.clear()

            pasta = var_pasta.get().strip()
            if not pasta or not os.path.isdir(pasta):
                ctk.CTkLabel(thumbs_scroll, text="Nenhuma pasta válida selecionada ainda.",
                             font=ctk.CTkFont(size=10), text_color=TXT_FAINT
                             ).pack(padx=10, pady=24)
                return
            try:
                from PIL import Image
                arquivos = sorted([f for f in os.listdir(pasta)
                                    if f.lower().endswith(EXTENSOES_IMG)])
            except Exception:
                arquivos = []

            if not arquivos:
                ctk.CTkLabel(thumbs_scroll, text="📭 Essa pasta não tem nenhuma foto (.jpg/.png/.webp).",
                             font=ctk.CTkFont(size=10), text_color=AMBER
                             ).pack(padx=10, pady=24)
                return

            MAX_PREVIEW = 12
            for nome_arq in arquivos[:MAX_PREVIEW]:
                try:
                    caminho_img = os.path.join(pasta, nome_arq)
                    with Image.open(caminho_img) as img:
                        img = img.convert("RGB")
                        img.thumbnail((64, 64))
                        ctk_img = ctk.CTkImage(light_image=img, dark_image=img,
                                                size=img.size)
                    self._thumb_refs_form.append(ctk_img)
                    ctk.CTkLabel(thumbs_scroll, image=ctk_img, text=""
                                 ).pack(side="left", padx=4, pady=4)
                except Exception:
                    continue
            if len(arquivos) > MAX_PREVIEW:
                ctk.CTkLabel(thumbs_scroll, text=f"+{len(arquivos) - MAX_PREVIEW}",
                             font=ctk.CTkFont(size=11, weight="bold"),
                             text_color=TXT_MUTED).pack(side="left", padx=8)

        var_pasta.trace_add("write", atualizar_miniaturas)
        atualizar_miniaturas()

        # ════════════════════════════════════════════════════════════════
        # PRÉVIA de rotação
        # ════════════════════════════════════════════════════════════════
        section("👁️  PRÉVIA DA ROTAÇÃO")
        preview_lbl = ctk.CTkLabel(scroll, text="",
                                    font=ctk.CTkFont(size=10, family="Consolas"),
                                    text_color=TXT_MUTED, justify="left", anchor="w",
                                    wraplength=540)
        preview_lbl.pack(fill="x", padx=14, pady=(4, 2))

        def atualizar_preview(*_):
            titulos = [e.get().strip() for e in titulo_entries if e.get().strip()]
            descs   = [tb.get("1.0", "end").strip() for tb in desc_entries]
            n_posts = 0  # simula postagens 0..3 para mostrar rotação
            with db_conn() as conn:
                res = conn.execute("SELECT COUNT(*) FROM postagens WHERE produto_id=?",
                                   (pid,)).fetchone() if pid else None
                n_posts = res[0] if res else 0

            linhas = []
            for i in range(min(4, max(len(titulos), 2))):
                t_idx = (n_posts + i) % len(titulos) if titulos else 0
                t     = titulos[t_idx] if titulos else "—"
                linhas.append(f'  Postagem +{i}:  "' + t[:60] + '"')
            preview_lbl.configure(text="\n".join(linhas) if linhas else "")

        # Atualiza preview ao digitar
        win.after(500, atualizar_preview)
        win.bind("<KeyRelease>", lambda e: win.after(300, atualizar_preview))

        # ════════════════════════════════════════════════════════════════
        # BOTÕES
        # ════════════════════════════════════════════════════════════════
        def salvar():
            # Coleta títulos — pelo menos 1 obrigatório
            titulos = [e.get().strip() for e in titulo_entries if e.get().strip()]
            if not titulos:
                ui_aviso(win, "Campo obrigatório", "Adicione pelo menos 1 título.", tipo="erro")
                return

            preco_bruto = e_preco.get().strip()
            if not preco_bruto:
                ui_aviso(win, "Campo obrigatório", "O Preço é obrigatório.", tipo="erro")
                return
            preco_normalizado = _normalizar_preco(preco_bruto)
            if preco_normalizado is None:
                ui_aviso(win, "Preço inválido",
                         "Digite só o número do preço (ex.: 150 ou 150,90).\n"
                         "Não é preciso escrever \"R$\" ou \"reais\".", tipo="erro")
                return
            preco = preco_normalizado

            pasta = var_pasta.get().strip()
            if pasta and not os.path.isdir(pasta):
                ui_aviso(win, "Pasta inválida", "A pasta de fotos informada não existe.", tipo="erro")
                return
            if not pasta:
                if not ui_confirm(
                    win, "Sem pasta de fotos",
                    "Esse produto está sendo salvo sem nenhuma pasta de fotos.\n"
                    "Anúncios sem foto tendem a ter desempenho muito pior no "
                    "Facebook Marketplace, e o bot pode falhar ao tentar postar.\n\n"
                    "Salvar assim mesmo?",
                    texto_confirmar="Salvar sem fotos"
                ):
                    return
            elif self._contar_fotos(pasta) == 0:
                if not ui_confirm(
                    win, "Pasta sem fotos",
                    "A pasta escolhida existe, mas não tem nenhuma imagem "
                    "(.jpg, .jpeg, .png ou .webp) dentro dela.\n\n"
                    "Salvar assim mesmo?",
                    texto_confirmar="Salvar assim mesmo"
                ):
                    return

            # Coleta descrições e tags
            descs = [tb.get("1.0", "end").strip() for tb in desc_entries]
            descs = [d for d in descs if d]
            tags  = [e.get().strip() for e in tags_entries if e.get().strip()]

            # Serializa como JSON
            titulos_json   = json.dumps(titulos,   ensure_ascii=False)
            descricoes_json = json.dumps(descs,     ensure_ascii=False) if descs else None
            tags_json       = json.dumps(tags,      ensure_ascii=False) if tags  else None

            # Campo legado = primeira variação (compatibilidade)
            dados = {
                "titulo":        titulos[0],
                "preco":         preco,
                "categoria":     var_cat.get(),
                "condicao":      var_cond.get(),
                "descricao":     descs[0] if descs else "",
                "tags":          tags[0]  if tags  else "",
                "pasta_fotos":   pasta,
                "titulos_json":  titulos_json,
                "descricoes_json": descricoes_json,
                "tags_json":     tags_json,
            }
            if is_edit:
                db_update(pid, dados)
            else:
                db_insert(dados)
            win.destroy()
            self.renderizar_lista_produtos()

        # ════════════════════════════════════════════════════════════════
        # CHECKLIST DE COMPLETUDE — fixo embaixo, visível mesmo com scroll
        # ════════════════════════════════════════════════════════════════
        # Dá pro usuário leigo uma resposta visual e imediata de "falta
        # algo?" sem precisar entender de cabeça as regras do Marketplace
        # (foto obrigatória pra bom desempenho, preço/título obrigatórios).
        checklist_frame = ctk.CTkFrame(win, fg_color=BG_HEADER, corner_radius=0)
        checklist_frame.pack(fill="x", padx=0, pady=0, side="bottom")
        lbl_checklist = ctk.CTkLabel(
            checklist_frame, text="", font=ctk.CTkFont(size=10.5),
            text_color=TXT_MUTED, justify="left", anchor="w", wraplength=560)
        lbl_checklist.pack(fill="x", padx=14, pady=(8, 8))

        def atualizar_checklist(*_):
            itens = []
            tem_titulo = any(e.get().strip() for e in titulo_entries)
            itens.append(("Título", tem_titulo))
            preco_ok = _normalizar_preco(e_preco.get()) is not None
            itens.append(("Preço", preco_ok))
            pasta_val = var_pasta.get().strip()
            tem_fotos = bool(pasta_val) and os.path.isdir(pasta_val) and self._contar_fotos(pasta_val) > 0
            itens.append(("Fotos", tem_fotos))

            partes = []
            for nome, ok in itens:
                partes.append(f"{'✅' if ok else '⚠️'} {nome}")
            n_ok = sum(1 for _, ok in itens if ok)
            resumo = f"  ·  {n_ok}/{len(itens)} completo"
            cor = GREEN if n_ok == len(itens) else AMBER
            lbl_checklist.configure(text="   ".join(partes) + resumo, text_color=cor)

        atualizar_checklist()
        var_pasta.trace_add("write", atualizar_checklist)
        win.bind("<KeyRelease>", lambda e: (win.after(200, atualizar_checklist)), add="+")
        # também reage a cliques (marcar/desmarcar variações, escolher pasta)
        win.bind("<ButtonRelease-1>", lambda e: win.after(200, atualizar_checklist), add="+")

        btn_row = ctk.CTkFrame(win, fg_color=BG_SIDEBAR)
        btn_row.pack(fill="x", padx=0, pady=0, side="bottom")
        ctk.CTkButton(btn_row, text="💾  Salvar produto", command=salvar,
                       height=42, corner_radius=0,
                       fg_color=GREEN, hover_color=GREEN_HOVER,
                       font=ctk.CTkFont(size=13, weight="bold")
                       ).pack(side="left", expand=True, fill="x", padx=(12, 4), pady=10)
        ctk.CTkButton(btn_row, text="Cancelar", command=win.destroy,
                       height=42, corner_radius=0,
                       fg_color="transparent", hover_color=BG_CARD,
                       border_width=1, border_color=BORDER,
                       text_color=TXT_MUTED
                       ).pack(side="left", expand=True, fill="x", padx=(4, 12), pady=10)

    # ════════════════════════════════════════════════════════════════════
    # CONTROLE DA AUTOMAÇÃO
    # ════════════════════════════════════════════════════════════════════
    def _capturar_config_automacao(self):
        """Lê os widgets/variáveis do Tkinter usados dentro da automação e
        guarda um snapshot simples em self._cfg. Deve ser chamado sempre na
        thread principal (dentro do handler do botão), nunca de dentro da
        thread de trabalho — é exatamente essa a correção do bug de
        thread-safety do Tkinter."""
        try:
            limite_fotos = self.entry_limite_fotos.get().strip()
        except Exception:
            limite_fotos = "10"
        try:
            limite_grupos = self.entry_limite_grupos.get().strip()
        except Exception:
            limite_grupos = "20"
        try:
            grupos_bloqueados_raw = self.entry_grupos_bloqueados.get("1.0", "end").strip()
        except Exception:
            grupos_bloqueados_raw = ""
        try:
            grupos_permitidos_raw = self.entry_grupos_permitidos.get("1.0", "end").strip()
        except Exception:
            grupos_permitidos_raw = ""
        # Persiste as listas de palavras pra sobreviver a reinícios
        # do app (igual já fazemos com as configs do Telegram).
        config_set("grupos_palavras_bloqueadas", grupos_bloqueados_raw)
        config_set("grupos_palavras_permitidas", grupos_permitidos_raw)
        self._cfg = {
            "headless":      bool(self.check_headless.get()),
            "typing":        bool(self.check_typing.get()),
            "meetup":        bool(self.check_meetup.get()),
            "retirada":      bool(self.check_retirada.get()),
            "entrega":       bool(self.check_entrega.get()),
            "limite_fotos":  limite_fotos,
            "limite_grupos": limite_grupos,
            "grupos_auto":   bool(self.check_grupos_auto.get()),
            "grupos_bloqueados": _parse_palavras_bloqueadas(grupos_bloqueados_raw),
            "grupos_permitidos": _parse_palavras_bloqueadas(grupos_permitidos_raw),
        }

    def iniciar_automacao(self):
        if self.running:
            return
        selecionados = [pid for pid, v in self.product_vars.items() if v.get()]
        if not selecionados:
            ui_aviso(self, "Nada selecionado", "Selecione ao menos um produto para postar.", tipo="aviso")
            return

        sem_fotos_disponiveis = []
        produtos_selecionados = []
        for pid in selecionados:
            p = db_get_by_id(pid)
            produtos_selecionados.append(p)
            total    = self._contar_fotos(p['pasta_fotos'])
            usadas   = len(db_get_fotos_ja_usadas(pid))
            livres   = total - usadas
            if livres <= 0:
                sem_fotos_disponiveis.append(p['titulo'])

        if sem_fotos_disponiveis:
            nomes = "\n".join(f"- {t}" for t in sem_fotos_disponiveis)
            if not ui_confirm(
                self, "Sem fotos disponíveis",
                f"Os produtos abaixo não têm fotos novas disponíveis\n"
                f"(todas as fotos já foram usadas em anúncios ativos):\n\n{nomes}\n\n"
                f"Continuar mesmo assim? (o bot tentará usar fotos já utilizadas)",
                texto_confirmar="Continuar"
            ):
                return

        # Alerta de títulos muito parecidos entre os selecionados — evita o
        # erro comum de marcar sem querer o mesmo produto duas vezes (ou uma
        # variação quase idêntica) e publicar anúncio duplicado no Facebook.
        # Limitado a listas razoáveis (até 150 produtos) pra não pesar a
        # comparação par-a-par numa seleção gigante.
        if 2 <= len(produtos_selecionados) <= 150:
            pares_parecidos = []
            for i in range(len(produtos_selecionados)):
                for j in range(i + 1, len(produtos_selecionados)):
                    t1 = (produtos_selecionados[i]['titulo'] or "").strip().lower()
                    t2 = (produtos_selecionados[j]['titulo'] or "").strip().lower()
                    if not t1 or not t2:
                        continue
                    similaridade = difflib.SequenceMatcher(None, t1, t2).ratio()
                    if similaridade >= 0.82:
                        pares_parecidos.append((produtos_selecionados[i]['titulo'],
                                                 produtos_selecionados[j]['titulo']))
            if pares_parecidos:
                amostra = "\n".join(f"• \"{a[:35]}\"  ≈  \"{b[:35]}\"" for a, b in pares_parecidos[:5])
                if len(pares_parecidos) > 5:
                    amostra += f"\n… e mais {len(pares_parecidos) - 5} par(es)."
                if not ui_confirm(
                    self, "Títulos muito parecidos",
                    f"Encontrei {len(pares_parecidos)} par(es) de produtos selecionados com "
                    f"títulos quase iguais — pode ser o mesmo produto marcado duas vezes por "
                    f"engano:\n\n{amostra}\n\nContinuar mesmo assim?",
                    texto_confirmar="Continuar"
                ):
                    return

        self._capturar_config_automacao()
        self.running  = True
        self.dry_run  = self.var_dry_run.get()

        if not self.dry_run:
            plural = "anúncio" if len(selecionados) == 1 else "anúncios"
            linhas_preview = []
            for p in produtos_selecionados[:5]:
                total_fotos = self._contar_fotos(p['pasta_fotos'])
                usadas_p    = len(db_get_fotos_ja_usadas(p['id']))
                livres_p    = max(0, total_fotos - usadas_p)
                cat = p.get('categoria') or "sem categoria"
                titulo_p = p['titulo'][:26] + "…" if len(p['titulo']) > 26 else p['titulo']
                linhas_preview.append(f"• {titulo_p} — R$ {p['preco']} — {cat[:20]} — 📷{livres_p}")
            preview_txt = "\n".join(linhas_preview)
            if len(produtos_selecionados) > 5:
                preview_txt += f"\n… e mais {len(produtos_selecionados) - 5} produto(s)."

            if not ui_confirm(
                self, "Confirmar publicação",
                f"Você está prestes a publicar {len(selecionados)} {plural} de "
                f"verdade no Facebook Marketplace (Modo Teste está DESLIGADO).\n\n"
                f"{preview_txt}\n\n"
                f"Confira se está tudo certo antes de continuar.",
                texto_confirmar="Publicar agora"
            ):
                self.running = False
                return

        if self.dry_run:
            self.log("\n🧪 " + "═" * 44)
            self.log("🧪  MODO TESTE ATIVO — nenhum anúncio será publicado")
            self.log("🧪 " + "═" * 44)
        self.btn_start.configure(state="disabled")
        threading.Thread(target=self.run_logic, args=(selecionados,), daemon=True).start()

    def parar_automacao(self):
        self.running = False
        self.log("🛑 Parada solicitada. Encerrando após a tarefa atual...")

    def testar_login(self):
        """Abre o navegador só pra confirmar (ou renovar) a sessão do
        Facebook, sem postar nada — útil quando o usuário sabe/desconfia
        que a sessão caiu e quer resolver isso ANTES de tentar postar,
        em vez de descobrir no meio de uma automação."""
        if self.running:
            ui_aviso(self, "Aguarde", "Já existe uma operação em andamento.", tipo="aviso")
            return
        self._capturar_config_automacao()
        self.running = True
        self.btn_start.configure(state="disabled")
        self.log("\n🔑 Verificando sessão do Facebook...")
        threading.Thread(target=self._run_testar_login, daemon=True).start()

    def _run_testar_login(self):
        self._browser_lock.acquire()
        browser = None
        try:
            with PLAYWRIGHT_LOCK, sync_playwright() as p:
                try:
                    browser, page = self._abrir_browser_logado(p)
                    if page is not None:
                        self.log("✅ Sessão confirmada — login está válido.")
                        self.after(0, lambda: ui_aviso(
                            self, "Login OK", "A sessão do Facebook está válida "
                            "e pronta pra postar.", tipo="sucesso"))
                    else:
                        self.log("⚠️ Login não confirmado (janela fechada antes de terminar).")
                except Exception as e:
                    self.log_erro("Erro ao verificar login", e)
                finally:
                    if browser:
                        try: browser.close()
                        except Exception: pass
        finally:
            self._browser_lock.release()
            self._reset_botoes()

    def diagnosticar_categorias(self):
        """Abre o formulário de criação de anúncio de verdade no Facebook e
        lista TODAS as categorias que aparecem na tela nesse exato momento,
        sem publicar nada. Serve pra descobrir rapidamente quando o
        Facebook renomeia/reordena uma categoria (o que quebra o "match"
        automático) sem precisar mexer no código — o usuário só compara o
        nome que aparece no log com o nome cadastrado no produto e ajusta."""
        if self.running:
            ui_aviso(self, "Aguarde", "Já existe uma operação em andamento.", tipo="aviso")
            return
        self._capturar_config_automacao()
        self.running = True
        self.btn_start.configure(state="disabled")
        self.log("\n🔍 Abrindo o Facebook para listar as categorias disponíveis agora...")
        threading.Thread(target=self._run_diagnosticar_categorias, daemon=True).start()

    def _run_diagnosticar_categorias(self):
        self._browser_lock.acquire()
        browser = None
        try:
            with PLAYWRIGHT_LOCK, sync_playwright() as p:
                try:
                    browser, page = self._abrir_browser_logado(p)
                    if page is None:
                        self.log("⚠️ Diagnóstico cancelado (login não confirmado).")
                        return

                    page.goto('https://www.facebook.com/marketplace/create/item', timeout=60000)
                    self._aguardar_formulario_pronto(page, timeout_s=20)
                    self._check_bloqueio(page)
                    self._fechar_modais(page)

                    ctrl = self._find_first_visible(page, [
                        {"kind": "label",  "value": "Categoria"},
                        {"kind": "label",  "value": "Category"},
                        {"kind": "role",   "role": "combobox", "value": "Categoria"},
                        {"kind": "role",   "role": "combobox", "value": "Category"},
                        {"kind": "css",    "value": '[aria-label="Categoria"]'},
                        {"kind": "css",    "value": '[aria-label="Category"]'},
                    ], timeout_ms=5000)
                    if not ctrl:
                        self.log("⚠️ Não encontrei o campo de categoria no formulário. "
                                 "O Facebook pode ter mudado o layout da página.")
                        self._salvar_diagnostico(page, "diagnostico_categoria_campo_nao_achado")
                        return

                    ctrl.scroll_into_view_if_needed()
                    self.human_click(page, ctrl)
                    time.sleep(1.5)

                    opcoes = page.locator('[role="option"]').all()
                    nomes = []
                    for opt in opcoes:
                        try:
                            if opt.is_visible(timeout=300):
                                txt = opt.inner_text(timeout=300).strip()
                                if txt and txt not in nomes:
                                    nomes.append(txt)
                        except Exception:
                            continue

                    if nomes:
                        self.log(f"📋 {len(nomes)} categoria(s) encontrada(s) no Facebook agora:")
                        for nome_cat in nomes:
                            # Marca com ✅ se bate com alguma categoria já cadastrada no app
                            bate = any(_normalizar_texto(nome_cat) == _normalizar_texto(c)
                                       for c in CATEGORIAS)
                            marca = "✅" if bate else "  "
                            self.log(f"   {marca} {nome_cat}")
                        self.log("💡 Compare esses nomes com a categoria cadastrada no seu "
                                 "produto. Se o nome do Facebook mudou, me avise o nome novo "
                                 "que eu atualizo o mapa de categorias do robô.")
                        self._salvar_diagnostico(page, "diagnostico_categorias_lista")
                        self.after(0, lambda: ui_aviso(
                            self, "Diagnóstico concluído",
                            f"{len(nomes)} categoria(s) foram listadas no log de execução.\n"
                            f"Compare com o que está cadastrado nos seus produtos.",
                            tipo="sucesso"))
                    else:
                        self.log("⚠️ O campo de categoria abriu, mas nenhuma opção foi "
                                 "encontrada na tela. Salvando screenshot para análise.")
                        self._salvar_diagnostico(page, "diagnostico_categoria_sem_opcoes")
                except Exception as e:
                    self.log_erro("Erro ao diagnosticar categorias", e)
                finally:
                    if browser:
                        try: browser.close()
                        except Exception: pass
        finally:
            self._browser_lock.release()
            self._reset_botoes()

    def _toggle_dry_run(self):
        """Sincroniza self.dry_run com o checkbox e atualiza visual do botão Postar."""
        self.dry_run = self.var_dry_run.get()
        if self.dry_run:
            self.btn_start.configure(
                text="🧪  Testar (sem publicar)",
                fg_color=AMBER, hover_color="#d97706",
            )
            self.log("🧪 Modo Teste ATIVADO — o bot preencherá os formulários "
                     "mas NÃO clicará em Publicar.")
        else:
            self.btn_start.configure(
                text="🚀  Postar Selecionados",
                fg_color=GREEN, hover_color=GREEN_HOVER,
            )
            self.log("✅ Modo Teste DESATIVADO — postagem real ativada.")

    def _reset_botoes(self):
        self.running = False
        self.after(0, lambda: self.btn_start.configure(state="normal"))
        self.after(0, self._esconder_progresso)

    def _mostrar_progresso(self, atual, total, nome_produto=""):
        """Atualiza (e exibe, se ainda não estiver visível) a barra de
        progresso da automação. Chamado de dentro da thread de automação —
        por isso sempre agenda a atualização real via self.after()."""
        def _atualizar():
            if not self.progresso_frame.winfo_ismapped():
                self.progresso_frame.grid(row=0, column=0, columnspan=2,
                                            sticky="ew", pady=(0, 10))
            fracao = (atual / total) if total else 0
            self.barra_progresso.set(fracao)
            nome_curto = (nome_produto[:32] + "…") if len(nome_produto) > 32 else nome_produto
            texto = f"📦 {atual}/{total}"
            if nome_curto:
                texto += f" — {nome_curto}"
            self.lbl_progresso.configure(text=texto)
        self.after(0, _atualizar)

    def _esconder_progresso(self):
        try:
            self.progresso_frame.grid_remove()
            self.barra_progresso.set(0)
            self.lbl_progresso.configure(text="")
        except Exception:
            pass

    # ════════════════════════════════════════════════════════════════════
    # SIMULAÇÃO HUMANA
    # ════════════════════════════════════════════════════════════════════
    def human_type(self, element, text):
        try:
            element.fill("")
        except Exception:
            try:
                element.triple_click()
                element.press("Delete")
            except Exception:
                pass
        # CORREÇÃO: antes lia self.check_typing.get() direto aqui — esta
        # função roda por caractere digitado, dentro da thread de
        # automação; ler um BooleanVar do Tkinter repetidas vezes fora da
        # thread principal não é seguro. Agora lê do snapshot self._cfg,
        # capturado na thread principal antes da automação começar.
        if self._cfg.get("typing", True):
            for char in str(text):
                element.type(char)
                time.sleep(random.uniform(0.04, 0.12))
        else:
            element.fill(str(text))

    def human_click(self, page, element):
        try:
            box = element.bounding_box()
            if box:
                page.mouse.move(
                    box['x'] + box['width']  / 2 + random.uniform(-5, 5),
                    box['y'] + box['height'] / 2 + random.uniform(-5, 5),
                    steps=10)
                time.sleep(0.15)
        except Exception:
            pass
        element.click(force=True)

    # ════════════════════════════════════════════════════════════════════
    # HELPERS DE INTERAÇÃO
    # ════════════════════════════════════════════════════════════════════
    def _find_first_visible(self, page, candidatos, timeout_ms=2500):
        for cand in candidatos:
            kind, value = cand.get("kind"), cand.get("value")
            try:
                if kind == "label":
                    loc = page.get_by_label(value).first
                elif kind == "role":
                    loc = page.get_by_role(cand.get("role"), name=value, exact=False).first
                elif kind == "text":
                    loc = page.get_by_text(value, exact=False).first
                elif kind == "css":
                    loc = page.locator(value).first
                else:
                    continue
                if loc.is_visible(timeout=timeout_ms):
                    return loc
            except Exception:
                continue
        return None

    def _safe_fill(self, page, candidatos, valor, etapa):
        loc = self._find_first_visible(page, candidatos)
        if not loc:
            raise RuntimeError(f"{etapa}: campo não encontrado")
        try:
            loc.scroll_into_view_if_needed()
        except Exception:
            pass
        self.human_type(loc, valor)

    def _safe_click(self, page, candidatos, etapa):
        loc = self._find_first_visible(page, candidatos)
        if not loc:
            raise RuntimeError(f"{etapa}: elemento não encontrado")
        try:
            loc.scroll_into_view_if_needed()
        except Exception:
            pass
        self.human_click(page, loc)

    # ════════════════════════════════════════════════════════════════════
    # LOGIN
    # ════════════════════════════════════════════════════════════════════
    def _abrir_browser_logado(self, p):
        perfil_dir = self.conta_ativa.get("perfil_dir", PERFIL_DIR)
        # CORREÇÃO: lê do snapshot self._cfg (capturado na thread principal)
        # em vez de self.check_headless.get() direto na thread de trabalho.
        headless   = bool(self._cfg.get("headless", False))
        if headless and not os.path.isdir(perfil_dir):
            self.log("⚠️ Modo invisível ativado, mas ainda não existe login salvo. "
                      "Abrindo visível desta vez para você logar.")
            headless = False

        # CORREÇÃO: a versão anterior fazia uma pré-checagem própria do
        # Chromium (via p.chromium.executable_path) antes de tentar abrir.
        # Essa checagem podia dar falso negativo (ex: descompasso de versão
        # entre o pacote playwright instalado e a revisão do Chromium em
        # cache) mesmo com o navegador funcionando normalmente — o que
        # travava a automação à toa. Agora tentamos abrir direto (como o
        # Playwright já faz nativamente) e só acionamos a instalação
        # automática se o Chromium realmente não existir de verdade.
        try:
            return self._abrir_e_verificar_login(p, perfil_dir, headless)
        except Exception as e:
            msg = str(e)
            if "Executable doesn't exist" in msg or "playwright install" in msg.lower():
                self.log("⚠️ O Chromium do Playwright realmente não está instalado "
                          "nesta máquina. Tentando instalar automaticamente...")
                ok, _msg = self._checar_ou_instalar_chromium()
                if not ok:
                    raise RuntimeError(
                        "Não foi possível abrir o navegador porque o Chromium do "
                        "Playwright não está instalado e a instalação automática "
                        "falhou. Rode manualmente no terminal: "
                        "python -m playwright install chromium"
                    )
                return self._abrir_e_verificar_login(p, perfil_dir, headless)
            raise

    def _abrir_e_verificar_login(self, p, perfil_dir, headless):
        self.log(f"🌐 Abrindo navegador {'(modo invisível)' if headless else '(visível)'}...")
        browser = p.chromium.launch_persistent_context(
            user_data_dir=perfil_dir, headless=headless,
            viewport={"width": 1366, "height": 900},
            locale="pt-BR",
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
            args=['--disable-blink-features=AutomationControlled'])
        # Disfarça sinais óbvios de automação que diferenciam um Chromium
        # invisível de um Chrome comum pro Facebook, mesmo com a mesma sessão
        # salva — o motivo mais provável de "sessão válida, mas tela não
        # confirma" ser justamente o Facebook servindo algo diferente pro
        # modo invisível.
        try:
            browser.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
        except Exception:
            pass

        page = browser.pages[0] if browser.pages else browser.new_page()
        page.goto('https://www.facebook.com/', timeout=60000)

        self.log("🕵️ Verificando login...")

        def sessao_valida_por_cookie():
            """O cookie 'c_user' guarda o ID do usuário logado e existe
            independente de a interface ter renderizado corretamente — é um
            sinal bem mais confiável que procurar um botão/label na tela,
            que pode falhar só porque o Facebook serviu uma página
            diferente/degradada pro Chromium invisível."""
            try:
                cookies = browser.cookies()
                return any(c.get("name") == "c_user" and c.get("value") for c in cookies)
            except Exception:
                return False

        def logado_pela_tela():
            try:
                return (page.get_by_label("Sua foto do perfil").is_visible() or
                        page.get_by_label("Marketplace").is_visible() or
                        page.get_by_label("Your profile").is_visible())
            except Exception:
                return False

        def logado():
            return sessao_valida_por_cookie() or logado_pela_tela()

        if not logado():
            if headless:
                # Antes de desistir, dá mais algumas chances — o Facebook é
                # pesado pra renderizar e às vezes o check inicial "pega no
                # susto" a página ainda carregando, principalmente sem GPU
                # (headless). Isso evita cair pro modo visível à toa.
                confirmado_depois = False
                for _ in range(4):
                    time.sleep(3)
                    if logado():
                        confirmado_depois = True
                        break

                if not confirmado_depois:
                    # CORREÇÃO: antes, o código simplesmente desistia aqui e
                    # devolvia page=None, sem nenhuma forma automática de
                    # recuperação. Isso deixava a conta permanentemente presa
                    # em "modo invisível falha" — porque, depois da primeira
                    # tentativa, a pasta de perfil já existe (o Playwright
                    # cria o diretório mesmo quando o login nunca foi
                    # concluído), então o único aviso de "ainda não existe
                    # login salvo" lá em cima nunca dispara de novo. Na
                    # prática, o usuário ficava travado até lembrar de
                    # desmarcar "Modo Invisível" manualmente na barra
                    # lateral. Agora, sempre que o modo invisível não
                    # conseguir confirmar login, o bot fecha esse navegador
                    # e abre de novo em modo VISÍVEL automaticamente, pra
                    # você conseguir logar (ou resolver 2FA/checkpoint) na
                    # hora — sem precisar mexer em nenhuma configuração.
                    #
                    # CORREÇÃO 2: só faz sentido reabrir visível se a sessão
                    # realmente não existe. Se o cookie 'c_user' mostra que a
                    # conta ESTÁ logada (caso confirmado: login manual em modo
                    # visível funciona normalmente, mas a checagem visual do
                    # modo invisível não bate porque o Facebook serve uma
                    # tela diferente pro Chromium headless), reabrir visível
                    # de novo não resolveria nada — só atrapalharia o fluxo
                    # automático. Nesse caso, confiamos no cookie e seguimos.
                    if sessao_valida_por_cookie():
                        self.log("⚠️ A tela não confirmou o login visualmente, mas o "
                                 "cookie de sessão mostra que a conta está logada — "
                                 "seguindo em frente mesmo assim.")
                    else:
                        self.log("❌ Não foi possível confirmar o login em modo invisível "
                                 "(conta provavelmente nunca logada nesse perfil, ou sessão "
                                 "expirada). Reabrindo em modo visível para você logar...")
                        try:
                            browser.close()
                        except Exception:
                            pass
                        return self._abrir_e_verificar_login(p, perfil_dir, headless=False)
            else:
                self.log("🔑 Faça login manualmente no navegador. Aguardando...")
                while not logado():
                    if not self.running:
                        return browser, None
                    time.sleep(2)

        self.log("✅ Login confirmado.")
        return browser, page

    def _check_bloqueio(self, page):
        url = page.url.lower()
        bloqueado = any(k in url for k in ['checkpoint', 'captcha', 'login?', 'recover'])
        if not bloqueado:
            return

        headless = bool(self._cfg.get("headless", False))

        if headless:
            # Em modo invisível não há navegador visível para o usuário
            # resolver o checkpoint/captcha manualmente. Esperar aqui em
            # "while True" travaria o bot indefinidamente (ou até o usuário
            # clicar em "Parar automação"), sem nenhum erro claro no log —
            # só parece "travado" no meio do produto. Em vez disso, falha
            # rápido com uma mensagem explícita: isso deixa o loop de
            # tentativas (que já existe no chamador) tratar como falha
            # normal, com retry e depois passando para o próximo produto.
            self.log("🚨 Verificação de segurança (checkpoint/captcha) detectada em modo "
                     "invisível. Não há navegador visível para resolver manualmente — "
                     "abortando esta tentativa em vez de travar.")
            self._salvar_diagnostico(page, "checkpoint_headless")
            raise RuntimeError(
                f"Checkpoint/verificação de segurança detectada em modo invisível "
                f"(URL: {page.url[:120]}). Rode em modo visível para resolver "
                f"manualmente e destravar a conta."
            )

        self.log("🚨 Verificação de segurança detectada. Resolva no navegador para continuar...")
        while True:
            time.sleep(2)
            if not any(k in page.url.lower() for k in ['checkpoint', 'captcha', 'login?', 'recover']):
                break
            if not self.running:
                break
        self.log("▶️ Continuando...")

    # ════════════════════════════════════════════════════════════════════
    # 1. SELEÇÃO DE FOTOS NÃO USADAS (memória de fotos)
    # ════════════════════════════════════════════════════════════════════
    def _selecionar_fotos_disponiveis(self, produto_id, pasta_fotos, limite):
        """Retorna lista de caminhos de fotos ainda não usadas em postagens ativas.
        Se não houver fotos novas suficientes, completa com as menos recentemente usadas.

        A comparação usa lowercase em ambos os lados para ser consistente com
        db_get_fotos_ja_usadas e db_registrar_postagem (fix bug case-insensitive).
        """
        if not pasta_fotos or not os.path.isdir(pasta_fotos):
            return []

        todas = sorted([
            f for f in os.listdir(pasta_fotos)
            if f.lower().endswith(EXTENSOES_IMG)
        ])

        # db_get_fotos_ja_usadas já retorna lowercase; comparamos com f.lower()
        usadas = db_get_fotos_ja_usadas(produto_id)
        novas  = [f for f in todas if f.lower() not in usadas]
        ja_usadas_lista = [f for f in todas if f.lower() in usadas]

        # CORREÇÃO: antes disto pegávamos sempre "as primeiras N" da lista
        # ordenada por nome (novas[:limite]) — não era aleatório de verdade,
        # só ia consumindo a pasta em sequência (1,2,3,4 depois 5,6,7...).
        # Isso fazia o anúncio sair só com fotos de um mesmo ângulo quando
        # as fotos estavam organizadas em blocos (ex: 1-10 traseira, 11-20
        # tela...). Agora embaralhamos as duas listas antes de escolher,
        # pra pegar fotos de pontos aleatórios da pasta em cada postagem.
        random.shuffle(novas)
        random.shuffle(ja_usadas_lista)

        if len(novas) >= limite:
            escolhidas = novas[:limite]
        elif novas:
            # Tem menos fotos novas que o limite: usa as novas + completa com antigas
            faltam     = limite - len(novas)
            escolhidas = novas + ja_usadas_lista[:faltam]
            self.log(f"⚠️ Apenas {len(novas)} foto(s) nova(s). "
                      f"Completando com {len(ja_usadas_lista[:faltam])} foto(s) já usada(s).")
        else:
            # Sem fotos novas — usa fotos aleatórias da pasta
            escolhidas = ja_usadas_lista[:limite]
            self.log("⚠️ Nenhuma foto nova disponível. Usando fotos da pasta normalmente.")

        random.shuffle(escolhidas)

        self.log(f"📷 Fotos selecionadas: {len(escolhidas)} "
                 f"({len(novas)} novas, {len(ja_usadas_lista)} já usadas disponíveis na pasta)")
        return [os.path.join(pasta_fotos, f) for f in escolhidas]

    # ── Sinais de que um anúncio foi excluído/não existe mais no Facebook ──
    # Compartilhado entre a verificação de anúncios e a coleta de métricas,
    # pra que os dois lugares detectem exclusão manual da mesma forma.
    _SINAIS_ANUNCIO_REMOVIDO = [
        # Português
        "não está mais disponível",
        "este item não está",
        "anúncio não encontrado",
        "classificado não encontrado",
        "item removido",
        "esta página não está disponível",
        # Inglês
        "this listing is no longer available",
        "item not found",
        "listing not found",
        "this item is no longer",
        "page not found",
        "content not found",
        "this content isn't available",
    ]

    # ════════════════════════════════════════════════════════════════════
    # 2. POSTAGEM DE UM PRODUTO — versão v3 (IA resiliente)
    # ════════════════════════════════════════════════════════════════════

    # ── Mapa de categorias: nome cadastrado → variações aceitas pelo FB ──
    _MAPA_CATEGORIAS = {
        "Ferramentas":                        ["Ferramentas", "Tools", "Ferramentas e equipamentos"],
        "Móveis":                             ["Móveis", "Furniture"],
        "Jardim":                             ["Jardim", "Garden", "Jardim e ar livre"],
        "Eletrodomésticos":                   ["Eletrodomésticos", "Appliances", "Electrodomésticos"],
        "Artigos para casa":                  ["Artigos para casa", "Home goods", "Artigos domésticos"],
        "Entretenimento (Livros, Filmes, Música)": ["Entretenimento", "Entertainment", "Livros", "Movies & music"],
        "Videogames":                         ["Videogames", "Video games", "Jogos"],
        "Roupas e calçados masculinos":       ["Roupas e calçados masculinos", "Men's clothing & shoes", "Masculino"],
        "Roupas e calçados femininos":        ["Roupas e calçados femininos", "Women's clothing & shoes", "Feminino"],
        "Joias e acessórios":                 ["Joias e acessórios", "Jewelry & accessories", "Jóias"],
        "Bolsas e malas":                     ["Bolsas e malas", "Bags & luggage"],
        "Saúde e beleza":                     ["Saúde e beleza", "Health & beauty"],
        "Bebê e criança":                     ["Bebê e criança", "Baby & kids"],
        "Brinquedos e jogos":                 ["Brinquedos e jogos", "Toys & games"],
        "Pet shop (Artigos para animais)":    ["Pet shop", "Pet supplies", "Artigos para animais"],
        "Eletrônicos e computadores":         ["Eletrônicos e computadores", "Computadores e eletrônicos",
                                                "Electronics & computers", "Computers & electronics",
                                                "Eletrônicos", "Computadores", "Informática",
                                                "Eletrônicos e informática", "Informática e eletrônicos",
                                                "Electronics", "Computers"],
        "Celulares":                          ["Celulares", "Cell phones", "Smartphones", "Telefones",
                                                "Celular e tablet", "Celular e Tablet", "Cell Phones & Accessories",
                                                "Celulares e acessórios", "Celulares e Acessórios",
                                                "Telefones celulares", "Celular", "Phones"],
        "Peças automotivas":                  ["Peças automotivas", "Auto parts", "Automóveis"],
        "Esporte e atividades ao ar livre":   ["Esporte e atividades ao ar livre", "Sporting goods", "Esporte"],
        "Instrumentos musicais":              ["Instrumentos musicais", "Musical instruments"],
        "Antiguidades e colecionáveis":       ["Antiguidades e colecionáveis", "Antiques & collectibles"],
        "Artes e artesanato":                 ["Artes e artesanato", "Arts & crafts"],
        "Diversos":                           ["Diversos", "Miscellaneous", "Other"],
    }

    # ── Mapa de condições: nome cadastrado → variações aceitas pelo FB ──
    _MAPA_CONDICOES = {
        "Novo":                  ["Novo", "New"],
        "Usado - como novo":     ["Usado - como novo", "Used - Like new", "Like new"],
        "Usado - bom estado":    ["Usado - bom estado", "Used - Good", "Good"],
        "Usado - regular":       ["Usado - regular", "Used - Fair", "Fair"],
    }

    def _aguardar_formulario_pronto(self, page, timeout_s=15):
        """Aguarda o formulário de criação de item estar estável no DOM."""
        # Espera um campo de texto aparecer (indica que o formulário carregou)
        inicio = time.time()
        while time.time() - inicio < timeout_s:
            try:
                vis = (
                    page.get_by_label("Título", exact=False).is_visible(timeout=1000) or
                    page.get_by_label("Title",  exact=False).is_visible(timeout=1000)
                )
                if vis:
                    time.sleep(0.8)   # deixa o resto do JS renderizar
                    return
            except Exception:
                pass
            time.sleep(1)
        # Se não encontrou, aguarda mais um pouco como fallback
        time.sleep(3)

    def _fechar_modais(self, page):
        """Fecha diálogos/popups que podem bloquear o formulário."""
        for _ in range(3):
            try:
                # Botão "Não agora" / "Not now" em popups de permissão
                for texto in ["Não agora", "Not now", "Fechar", "Close", "Ignorar", "Dismiss"]:
                    btn = page.get_by_role("button", name=texto, exact=False).first
                    if btn.is_visible(timeout=400):
                        btn.click(force=True)
                        time.sleep(0.5)
            except Exception:
                pass
            try:
                page.keyboard.press("Escape")
                time.sleep(0.3)
            except Exception:
                break

    def _normalizar_preco(self, preco_bruto):
        """Converte preço no formato BR/US para número inteiro como string."""
        preco_raw = str(preco_bruto).strip()
        preco_raw = preco_raw.replace("R$", "").replace("$", "").replace(" ", "").strip()
        if "." in preco_raw and "," in preco_raw:
            preco_raw = preco_raw.replace(".", "").replace(",", ".")
        elif "," in preco_raw and "." not in preco_raw:
            preco_raw = preco_raw.replace(",", ".")
        elif "." in preco_raw and "," not in preco_raw:
            ultimo_grupo = preco_raw.split(".")[-1]
            if len(ultimo_grupo) == 3:
                preco_raw = preco_raw.replace(".", "")
        else:
            preco_raw = preco_raw.replace(",", "")
        try:
            return str(int(round(float(preco_raw))))
        except ValueError:
            return str(preco_bruto)

    def _preencher_com_retry(self, page, candidatos, valor, label, tentativas=3):
        """Preenche um campo com retry automático e verificação de conteúdo."""
        for tentativa in range(1, tentativas + 1):
            try:
                loc = self._find_first_visible(page, candidatos, timeout_ms=3000)
                if not loc:
                    raise RuntimeError(f"Campo '{label}' não encontrado (tentativa {tentativa})")
                loc.scroll_into_view_if_needed()
                self.human_type(loc, valor)
                # Verifica se o valor foi realmente inserido
                time.sleep(0.4)
                val_atual = ""
                try:
                    val_atual = loc.input_value(timeout=500)
                except Exception:
                    try:
                        val_atual = loc.inner_text(timeout=500)
                    except Exception:
                        pass
                if val_atual.strip():
                    return True   # sucesso
                self.log(f"⚠️ Campo '{label}' parece vazio após preenchimento — retentando...")
                time.sleep(1)
            except Exception as e:
                if tentativa == tentativas:
                    raise RuntimeError(f"Campo '{label}' falhou após {tentativas} tentativas: {e}")
                time.sleep(1.5)
        return False

    def _selecionar_categoria_smart(self, page, categoria):
        """Seleciona categoria usando 5 estratégias em cascata.
        Retorna True em caso de sucesso, False se todas falharem.
        """
        # Lista de textos a tentar, incluindo variações mapeadas
        textos = self._MAPA_CATEGORIAS.get(categoria, [categoria])
        textos_unicos = list(dict.fromkeys([categoria] + textos))  # sem duplicatas

        # Se já descobrimos, numa postagem anterior, qual texto o Facebook
        # aceita pra essa categoria, tenta ele PRIMEIRO — pula direto pro
        # que funciona em vez de percorrer o mapa fixo de novo toda vez.
        texto_cache = _categoria_cache_get_texto(categoria)
        if texto_cache:
            if texto_cache in textos_unicos:
                textos_unicos.remove(texto_cache)
            textos_unicos.insert(0, texto_cache)

        # ── Estratégia 1: clicar no combobox/label e depois no option ──
        for _ in range(2):   # até 2 tentativas de abrir o dropdown
            try:
                ctrl = self._find_first_visible(page, [
                    {"kind": "label",  "value": "Categoria"},
                    {"kind": "label",  "value": "Category"},
                    {"kind": "role",   "role": "combobox", "value": "Categoria"},
                    {"kind": "role",   "role": "combobox", "value": "Category"},
                    {"kind": "css",    "value": '[aria-label="Categoria"]'},
                    {"kind": "css",    "value": '[aria-label="Category"]'},
                ], timeout_ms=3000)
                if ctrl:
                    ctrl.scroll_into_view_if_needed()
                    self.human_click(page, ctrl)
                    time.sleep(1.5)
                    # Tenta clicar em cada variação de texto da categoria
                    for texto in textos_unicos:
                        try:
                            opt = self._find_first_visible(page, [
                                {"kind": "role", "role": "option",  "value": texto},
                                {"kind": "text", "value": texto},
                            ], timeout_ms=1500)
                            if opt:
                                opt.scroll_into_view_if_needed()
                                self.human_click(page, opt)
                                time.sleep(0.8)
                                self.log(f"✅ Categoria: {categoria}")
                                _categoria_cache_salvar(categoria, texto)
                                return True
                        except Exception:
                            continue
                    break  # dropdown abriu mas nenhum option bateu
            except Exception:
                pass
            time.sleep(1)

        # ── Estratégia 2: digitar no campo para filtrar ──────────────────
        try:
            campo = self._find_first_visible(page, [
                {"kind": "css", "value": '[aria-label*="ategoria" i]'},
                {"kind": "css", "value": '[aria-label*="ategory" i]'},
                {"kind": "css", "value": 'input[placeholder*="ategoria" i]'},
                {"kind": "css", "value": 'input[placeholder*="ategory" i]'},
            ], timeout_ms=2000)
            if campo:
                campo.scroll_into_view_if_needed()
                campo.click(force=True)
                time.sleep(0.5)
                # Tenta o primeiro termo de busca significativo
                termo_busca = textos_unicos[0].split("(")[0].strip()[:15]
                campo.fill(termo_busca)
                time.sleep(1.5)
                for texto in textos_unicos:
                    try:
                        opt = self._find_first_visible(page, [
                            {"kind": "role", "role": "option",  "value": texto},
                            {"kind": "text", "value": texto},
                        ], timeout_ms=2000)
                        if opt:
                            opt.scroll_into_view_if_needed()
                            self.human_click(page, opt)
                            time.sleep(0.8)
                            self.log(f"✅ Categoria: {categoria} (via digitação)")
                            _categoria_cache_salvar(categoria, texto)
                            return True
                    except Exception:
                        continue
        except Exception:
            pass

        # ── Estratégia 3: clicar em qualquer option visível que contenha ──
        # palavras-chave da categoria (matching parcial).
        # CORREÇÃO: antes só tentava a 1ª palavra da 1ª variante — se o
        # Facebook mostrasse a categoria em ordem trocada (ex.: "Computadores
        # e eletrônicos" em vez de "Eletrônicos e computadores") ou com um
        # nome bem diferente, nenhuma palavra batia e a categoria era dada
        # como "não encontrada" mesmo estando visível na tela. Agora tenta
        # TODAS as palavras significativas de TODAS as variantes cadastradas
        # antes de desistir.
        try:
            palavras_chave = []
            for txt_variante in textos_unicos:
                for palavra in txt_variante.replace("(", " ").replace(")", " ").split():
                    palavra_norm = palavra.strip(",.").lower()
                    if len(palavra_norm) >= 4 and palavra_norm not in palavras_chave:
                        palavras_chave.append(palavra_norm)

            todos_opts = page.locator('[role="option"], [role="listitem"]').all()
            for palavra_chave in palavras_chave:
                for opt in todos_opts:
                    try:
                        txt = opt.inner_text(timeout=300).lower()
                        if palavra_chave in txt and opt.is_visible(timeout=300):
                            opt.scroll_into_view_if_needed()
                            self.human_click(page, opt)
                            time.sleep(0.8)
                            self.log(f"✅ Categoria: {categoria} (matching parcial: '{txt[:30]}')")
                            _categoria_cache_salvar(categoria, txt)
                            return True
                    except Exception:
                        continue
        except Exception:
            pass

        # ── Estratégia 4: tentar via JavaScript (último recurso) ─────────
        try:
            # Abre dropdown via JS e clica na opção
            for texto in textos_unicos[:6]:
                result = page.evaluate(f"""
                    () => {{
                        const opts = [...document.querySelectorAll('[role="option"]')];
                        const alvo = opts.find(o => o.textContent.trim().toLowerCase()
                                                    .includes('{texto.lower()[:20]}'));
                        if (alvo) {{ alvo.click(); return true; }}
                        return false;
                    }}
                """)
                if result:
                    time.sleep(0.8)
                    self.log(f"✅ Categoria: {categoria} (via JS)")
                    _categoria_cache_salvar(categoria, texto)
                    return True
        except Exception:
            pass

        self.log(f"⚠️ Categoria '{categoria}' não encontrada — continuando sem ela.")
        try:
            slug = unicodedata.normalize('NFKD', categoria).encode('ascii', 'ignore').decode().replace(' ', '_')
            self._salvar_diagnostico(page, f"categoria_falhou_{slug}")
        except Exception:
            pass
        return False

    def _salvar_diagnostico(self, page, etiqueta):
        """Salva screenshot + HTML da página no momento da falha.

        Usado para investigar diferenças entre modo invisível e visível
        (ex.: Facebook entregando um layout/DOM diferente para o
        Chromium headless). Os arquivos vão para ./diagnosticos/.
        """
        try:
            os.makedirs(os.path.join(BASE_DIR, "diagnosticos"), exist_ok=True)
            ts   = datetime.now().strftime("%Y%m%d_%H%M%S")
            modo = "invisivel" if bool(self._cfg.get("headless", False)) else "visivel"
            base = os.path.join(BASE_DIR, "diagnosticos", f"{etiqueta}_{modo}_{ts}")
            page.screenshot(path=base + ".png", full_page=True)
            with open(base + ".html", "w", encoding="utf-8") as f:
                f.write(page.content())
            self.log(f"🩺 Diagnóstico salvo: {base}.png / .html")
        except Exception as e:
            self.log(f"⚠️ Não foi possível salvar diagnóstico: {e}")

    def _selecionar_condicao_smart(self, page, condicao):
        """Seleciona condição/estado usando múltiplas estratégias.
        Retorna True em caso de sucesso.
        """
        textos = self._MAPA_CONDICOES.get(condicao, [condicao])
        textos_unicos = list(dict.fromkeys([condicao] + textos))

        seletores_ctrl = [
            {"kind": "label", "value": "Condição"},
            {"kind": "label", "value": "Condition"},
            {"kind": "css",   "value": '[aria-label="Condição"]'},
            {"kind": "css",   "value": '[aria-label="Condition"]'},
            {"kind": "css",   "value": '[aria-label*="ondição" i]'},
            {"kind": "css",   "value": '[aria-label*="ondition" i]'},
            {"kind": "role",  "role": "combobox", "value": "Condição"},
            {"kind": "role",  "role": "combobox", "value": "Condition"},
        ]

        def _match_no_dropdown_aberto():
            """Já com o dropdown aberto na tela, tenta achar a opção certa.
            Primeiro tenta um match exato/normalizado (mais confiável).
            Se não achar, tenta um match por 'nível' (Novo vs Usado) —
            melhor postar com a condição aproximada do que travar
            completamente o anúncio inteiro."""
            todos_opts = page.locator('[role="option"]').all()

            # Estratégia exata: candidato aparece dentro do texto da opção
            # (CORREÇÃO: antes o check também aceitava o contrário — texto
            # da opção aparecendo dentro do candidato —, o que fazia uma
            # opção curta tipo "Novo" bater errado contra o candidato
            # "Usado - como novo" e selecionar a condição TROCADA sem
            # nenhum aviso. Agora só aceita candidato → dentro da opção.)
            for texto in textos_unicos:
                texto_norm = _normalizar_texto(texto)
                if len(texto_norm) < 3:
                    continue
                for opt in todos_opts:
                    try:
                        if not opt.is_visible(timeout=300):
                            continue
                        txt_norm = _normalizar_texto(opt.inner_text(timeout=300))
                        if texto_norm == txt_norm or texto_norm in txt_norm:
                            self.human_click(page, opt)
                            time.sleep(0.8)
                            self.log(f"✅ Condição: {condicao}")
                            return True
                    except Exception:
                        continue

            # Fallback por nível: o Facebook às vezes usa palavras
            # diferentes das que mapeamos. Em vez de travar o anúncio
            # inteiro, aceita qualquer opção do mesmo nível geral.
            nivel_novo = _normalizar_texto(condicao).startswith("novo")
            for opt in todos_opts:
                try:
                    if not opt.is_visible(timeout=300):
                        continue
                    txt_norm = _normalizar_texto(opt.inner_text(timeout=300))
                    if not txt_norm:
                        continue
                    eh_novo = "novo" in txt_norm or "new" in txt_norm
                    if nivel_novo == eh_novo:
                        self.human_click(page, opt)
                        time.sleep(0.8)
                        self.log(f"⚠️ Condição exata '{condicao}' não encontrada — "
                                 f"selecionada opção aproximada: '{opt.inner_text(timeout=300)[:30]}'")
                        return True
                except Exception:
                    continue
            return False

        def _dropdown_abriu(timeout_ms=1500):
            """Confirma que o popover realmente abriu antes de escanear
            opções — é exatamente a falta dessa checagem que causava o bug
            'condição invisível': o clique não abria o dropdown em modo
            headless, a função escaneava zero opções, desistia, e o campo
            ficava com o valor padrão do Facebook (que parece preenchido
            mas nunca foi de fato selecionado pelo bot)."""
            try:
                page.wait_for_selector('[role="option"]', timeout=timeout_ms, state="visible")
                return True
            except Exception:
                return False

        # ── Estratégia 1: abrir dropdown e clicar no option ─────────────
        # Até 3 tentativas — headless às vezes precisa de mais de um clique
        # pra o popover realmente abrir (mesmo problema do bug acima).
        for tentativa in range(3):
            try:
                ctrl = self._find_first_visible(page, seletores_ctrl, timeout_ms=3000)
                if not ctrl:
                    break
                ctrl.scroll_into_view_if_needed()
                self.human_click(page, ctrl)

                if not _dropdown_abriu():
                    # Não abriu — tenta de novo com Enter/Espaço antes de
                    # desistir dessa rodada, em vez de escanear 0 opções
                    # silenciosamente e devolver falso positivo de "campo
                    # já preenchido".
                    try:
                        ctrl.press("Enter")
                    except Exception:
                        pass
                    if not _dropdown_abriu(timeout_ms=1000):
                        time.sleep(0.8)
                        continue  # próxima tentativa do loop externo

                time.sleep(0.4)
                if _match_no_dropdown_aberto():
                    return True
                break
            except Exception:
                pass
            time.sleep(1)

        # ── Estratégia 2: via select nativo ─────────────────────────────
        try:
            selects = page.locator('select').all()
            for sel_el in selects:
                try:
                    for texto in textos_unicos:
                        sel_el.select_option(label=texto)
                        time.sleep(0.5)
                        self.log(f"✅ Condição: {condicao} (select nativo)")
                        return True
                except Exception:
                    continue
        except Exception:
            pass

        # ── Estratégia 3: via JS ─────────────────────────────────────────
        try:
            for texto in textos_unicos[:3]:
                result = page.evaluate(f"""
                    () => {{
                        const opts = [...document.querySelectorAll('[role="option"]')];
                        const alvo = opts.find(o => o.textContent.trim().toLowerCase()
                                                    .includes('{texto.lower()[:15]}'));
                        if (alvo) {{ alvo.click(); return true; }}
                        return false;
                    }}
                """)
                if result:
                    time.sleep(0.8)
                    self.log(f"✅ Condição: {condicao} (via JS)")
                    return True
        except Exception:
            pass

        # ── Verificação final: o que realmente ficou no campo? ───────────
        # Antes, o log dizia só "não selecionada" e parava por aí — mas o
        # campo quase nunca fica vazio (o Facebook pré-preenche um valor
        # padrão), então era fácil um humano olhar o print e achar que
        # tinha dado certo. Aqui a gente lê o valor real e avisa se ele
        # bate ou não com o que foi pedido, pra não ficar "invisível".
        valor_atual = None
        try:
            ctrl_final = self._find_first_visible(page, seletores_ctrl, timeout_ms=1500)
            if ctrl_final:
                valor_atual = ctrl_final.inner_text(timeout=1000).strip()
        except Exception:
            pass

        if valor_atual:
            bateu = any(_normalizar_texto(t) in _normalizar_texto(valor_atual)
                        for t in textos_unicos)
            if bateu:
                self.log(f"⚠️ Não consegui interagir com o campo Condição, mas o valor "
                         f"que já estava nele ('{valor_atual}') bate com o pedido "
                         f"('{condicao}') — seguindo, porém vale conferir manualmente.")
            else:
                self.log(f"❌ Condição ficou como '{valor_atual}' — DIFERENTE da pedida "
                         f"('{condicao}'). O anúncio pode sair com a condição errada.")
        else:
            self.log(f"⚠️ Condição '{condicao}' não selecionada — continuando.")

        self._salvar_diagnostico(page, "condicao")
        return False


    # Seletor usado para contar as prévias de foto no formulário de criação.
    # Além de blob:/data: (prévia local antes do processamento), inclui as
    # imagens já hospedadas no CDN do Facebook (fbcdn/scontent), pois o
    # Facebook costuma trocar a prévia local por uma URL https:// real assim
    # que termina de processar a foto. Contar só blob:/data: subestima o
    # resultado (e às vezes chega a 0/negativo mesmo com upload bem-sucedido).
    _SEL_FOTOS_PREVIEW = ('img[src^="blob:"], img[src^="data:"], '
                          'img[src*="fbcdn"], img[src*="scontent"]')

    def _contar_fotos_preview(self, page):
        try:
            return page.locator(self._SEL_FOTOS_PREVIEW).count()
        except Exception:
            return 0

    def _upload_fotos_smart(self, page, fotos):
        """Upload de fotos com múltiplas estratégias e confirmação robusta.
        Retorna lista de fotos que foram confirmadas no upload.
        """
        if not fotos:
            self.log("⚠️ Nenhuma foto disponível para este produto.")
            return []

        self.log(f"📤 Enviando {len(fotos)} foto(s)...")

        # ── Estratégia 1: clicar na área de fotos para ativar o input ───
        for sel_area in [
            '[aria-label="Adicionar fotos"]', '[aria-label="Add photos"]',
            '[aria-label*="foto" i]', '[aria-label*="photo" i]',
            'div:has-text("Adicione fotos")', 'div:has-text("Add photos")',
            'div:has-text("Add Photo")', 'div:has-text("Adicionar foto")',
        ]:
            try:
                area = page.locator(sel_area).first
                if area.is_visible(timeout=1000):
                    area.click(force=True)
                    time.sleep(0.8)
                    break
            except Exception:
                continue

        # Fecha qualquer popup "abrir câmera/fotos do celular" que possa surgir
        self._fechar_modais(page)

        # ── Estratégia 2: injetar arquivos em todos os inputs de arquivo ─
        upload_ok = False
        n_antes = self._contar_fotos_preview(page)

        inputs = []
        try:
            inputs = page.locator('input[type="file"]').all()
        except Exception:
            pass

        for inp in inputs:
            try:
                # Tenta sem scroll (alguns inputs ficam fora da tela)
                inp.set_input_files(fotos, timeout=12000)
                # Aguarda processamento do upload
                time.sleep(4)
                n_depois = self._contar_fotos_preview(page)
                if n_depois > n_antes:
                    upload_ok = True
                    break
            except Exception:
                continue

        # ── Estratégia 3: forçar clique no input via JS ──────────────────
        if not upload_ok:
            try:
                page.evaluate("""
                    () => {
                        const inp = document.querySelector('input[type="file"]');
                        if (inp) inp.dispatchEvent(new MouseEvent('click', {bubbles: true}));
                    }
                """)
                time.sleep(0.5)
                inputs2 = page.locator('input[type="file"]').all()
                for inp in inputs2:
                    try:
                        inp.set_input_files(fotos, timeout=12000)
                        time.sleep(4)
                        n_depois = self._contar_fotos_preview(page)
                        if n_depois > n_antes:
                            upload_ok = True
                            break
                    except Exception:
                        continue
            except Exception:
                pass

        if upload_ok:
            # Aguarda todas as fotos processarem (até 40s)
            n_atual = n_antes
            for _ in range(40):
                try:
                    n_atual = self._contar_fotos_preview(page)
                    if n_atual >= n_antes + len(fotos):
                        break
                    # Verifica se ainda há spinner de upload
                    tem_loading = page.locator('[aria-label*="carregando" i], [aria-label*="loading" i], '
                                               '[data-visualcompletion="loading-state"]').count() > 0
                    if not tem_loading and n_atual > n_antes:
                        break
                except Exception:
                    pass
                time.sleep(1)

            n_final = max(n_atual - n_antes, 0)
            if n_final <= 0:
                # Não mascara mais o resultado com um "~1" falso: se a contagem
                # não subiu, isso é um sinal real de que algo pode ter dado
                # errado (mesmo que o Facebook aceite a foto de qualquer forma).
                self.log("⚠️ Upload sinalizado como OK, mas a contagem de prévias "
                         "não subiu — não foi possível confirmar quantas fotos "
                         "foram realmente processadas.")
            elif n_final < len(fotos):
                self.log(f"⚠️ Upload confirmado: {n_final}/{len(fotos)} foto(s) "
                         f"processadas (menos do que o esperado).")
            else:
                self.log(f"✅ Upload confirmado: {n_final}/{len(fotos)} foto(s) processadas.")
        else:
            self.log("⚠️ Upload de fotos não confirmado — o anúncio pode ficar sem foto.")

        # Fecha popups que possam ter surgido após o upload
        self._fechar_modais(page)
        time.sleep(1.5)

        # CORREÇÃO: esta função sempre retornava a lista `fotos` completa,
        # mesmo quando upload_ok era False (docstring dizia "retorna lista
        # de fotos que foram confirmadas no upload", mas o código nunca
        # filtrava nada). Isso fazia com que db_registrar_postagem marcasse
        # essas fotos como "já usadas" na memória de fotos mesmo quando elas
        # nunca chegaram a ser enviadas ao Facebook — com falhas de upload
        # recorrentes, o produto ia "gastando" fotos da memória à toa.
        # Agora, se o upload não foi confirmado, retornamos lista vazia.
        if not upload_ok:
            return []
        return fotos

    def _verificar_erros_formulario(self, page):
        """Detecta mensagens de erro de validação do FB e as loga.
        Retorna lista de strings com os erros encontrados (vazia = sem erros).
        """
        erros = []
        try:
            # Seletores comuns de erro no FB Marketplace
            sels_erro = [
                '[role="alert"]',
                '.x1lliihq[aria-live="polite"]',
                '[aria-invalid="true"]',
                'div:has-text("campo obrigatório")',
                'div:has-text("required field")',
                'div:has-text("Insira um valor")',
                'div:has-text("Enter a value")',
                'div:has-text("Este campo")',
            ]
            for sel in sels_erro:
                try:
                    els = page.locator(sel).all()
                    for el in els:
                        txt = el.inner_text(timeout=300).strip()
                        if txt and len(txt) < 200 and txt not in erros:
                            erros.append(txt)
                except Exception:
                    continue
        except Exception:
            pass
        return erros

    def _navegar_e_publicar(self, page, titulo_usar, fotos, marcar_grupos, limite_grupos, condicao=None):
        """Navega pelas etapas do formulário FB e clica em Publicar.
        Retorna (fotos, url_publicado, fb_listing_id).
        Detecta botões desativados, erros de validação e loops infinitos.
        """
        import re as _re
        url_publicado = ""
        etapas_navegadas = 0
        max_etapas = 8  # Aumentado para acomodar fluxos com mais telas
        condicao_recuperada = False  # só tenta re-selecionar a Condição 1x

        for iteracao in range(max_etapas):
            # Fecha modais / dialogs que possam bloquear os botões
            self._fechar_modais(page)

            try:
                page.wait_for_load_state("domcontentloaded", timeout=8000)
            except Exception:
                pass
            time.sleep(1.2)
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            time.sleep(0.8)

            # ── Marca grupos se habilitado ──────────────────────────────
            if marcar_grupos and limite_grupos > 0:
                palavras_bloqueadas = self._cfg.get("grupos_bloqueados", [])
                palavras_permitidas = self._cfg.get("grupos_permitidos", [])
                self._marcar_todos_grupos(page, limite_grupos, palavras_bloqueadas,
                                           palavras_permitidas)

            # ── Verifica erros de validação antes de tentar avançar ─────
            erros = self._verificar_erros_formulario(page)
            if erros:
                for erro in erros[:3]:
                    self.log(f"⚠️ Erro de formulário: {erro[:80]}")

            # ── Tenta encontrar botão Publicar (habilitado) ──────────────
            loc_pub = None
            # Primeiro busca um botão ATIVO (não desabilitado)
            for cand in [
                ("role", "button", "Publicar"),
                ("role", "button", "Publish"),
                ("css",  None,     '[aria-label="Publicar"]'),
                ("css",  None,     '[aria-label="Publish"]'),
                ("css",  None,     'button[name="Publicar"]'),
                ("css",  None,     'button[name="Publish"]'),
            ]:
                try:
                    if cand[0] == "role":
                        loc = page.get_by_role(cand[0], name=cand[2], exact=False).first
                    else:
                        loc = page.locator(cand[2]).first
                    if loc.is_visible(timeout=1500):
                        # Verifica se está habilitado
                        desabilitado = loc.get_attribute("disabled") is not None or \
                                       loc.get_attribute("aria-disabled") == "true"
                        if not desabilitado:
                            loc_pub = loc
                            break
                        else:
                            self.log("⚠️ Botão 'Publicar' encontrado mas desabilitado "
                                     "— possível campo obrigatório vazio.")
                except Exception:
                    continue

            if loc_pub:
                loc_pub.scroll_into_view_if_needed()
                time.sleep(0.5)

                # ── MODO TESTE ───────────────────────────────────────────
                if self.dry_run:
                    self.log(f"🧪 Botão 'Publicar' encontrado — MODO TESTE, não clicando.")
                    self.log(f"🧪 Formulário '{titulo_usar[:40]}' preenchido com sucesso.")
                    os.makedirs(os.path.join(BASE_DIR, "testes"), exist_ok=True)
                    ts   = datetime.now().strftime("%Y%m%d_%H%M%S")
                    slug = "".join(c for c in titulo_usar if c.isalnum() or c in " _")[:30]
                    slug = slug.strip().replace(" ", "_")
                    path_ss = os.path.join(BASE_DIR, "testes", f"teste_{slug}_{ts}.png")
                    try:
                        page.screenshot(path=path_ss, full_page=True)
                        self.log(f"📸 Screenshot salvo em: {path_ss}")
                    except Exception as e:
                        self.log(f"⚠️ Não foi possível salvar screenshot: {e}")
                    return fotos, "", ""

                # ── MODO NORMAL ──────────────────────────────────────────
                self.human_click(page, loc_pub)
                self.log("🖱️ Clicado em Publicar — aguardando confirmação...")

                # Aguarda a navegação pós-publicação (até 35s — postar em
                # vários grupos ao mesmo tempo deixa o Facebook mais lento
                # pra confirmar do que uma postagem só no Marketplace).
                url_antes = page.url
                erro_tela = ""
                for _ in range(35):
                    time.sleep(1)

                    # Às vezes o Facebook abre um diálogo de confirmação
                    # extra (ex.: aviso sobre postar em vários grupos de
                    # uma vez) que trava a publicação até ser respondido.
                    try:
                        dialogo = page.get_by_role("dialog").first
                        if dialogo.is_visible(timeout=300):
                            for texto_btn in ["Confirmar", "Continuar", "Publicar mesmo assim",
                                              "Publicar", "OK", "Entendi", "Continue", "Post Anyway"]:
                                try:
                                    btn_dlg = dialogo.get_by_role("button", name=texto_btn, exact=False).first
                                    if btn_dlg.is_visible(timeout=300):
                                        self.log(f"💬 Diálogo de confirmação detectado — clicando em '{texto_btn}'...")
                                        self.human_click(page, btn_dlg)
                                        time.sleep(1.5)
                                        break
                                except Exception:
                                    continue
                    except Exception:
                        pass

                    url_atual = page.url
                    # URL mudou → publicado com sucesso
                    if url_atual != url_antes and "create" not in url_atual:
                        url_publicado = url_atual
                        break
                    # Verifica se ainda está na página de criação (possível erro)
                    if "create" not in url_atual:
                        url_publicado = url_atual
                        break
                else:
                    # CORREÇÃO: antes, esgotar o timeout sem a URL mudar era
                    # tratado como sucesso (assumia url_publicado = page.url,
                    # mesmo ainda na tela de criação, e seguia para o log
                    # "Publicado com sucesso!"). Isso gerava falsos positivos:
                    # a postagem era gravada no banco como "Ativa" com uma
                    # URL inválida, mesmo quando o Facebook nunca confirmou a
                    # publicação (ex.: erro de validação, bloqueio, etc.).
                    # Agora, se ainda estivermos na página de criação após o
                    # timeout, tratamos como falha e lançamos um erro — o que
                    # aciona o retry automático já existente em
                    # _run_logic_corpo, em vez de mascarar a falha.
                    if "create" in page.url:
                        # Tenta capturar a mensagem de erro real exibida pelo
                        # Facebook na tela (banner/toast/alerta), pra não
                        # depender só de "deu timeout" no log.
                        try:
                            for sel in ['[role="alert"]', '[aria-live="assertive"]',
                                        '[aria-live="polite"]']:
                                loc_err = page.locator(sel).first
                                if loc_err.is_visible(timeout=500):
                                    txt = (loc_err.inner_text(timeout=500) or "").strip()
                                    if txt:
                                        erro_tela = txt[:200]
                                        break
                        except Exception:
                            pass

                        os.makedirs(os.path.join(BASE_DIR, "erros"), exist_ok=True)
                        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                        try:
                            page.screenshot(
                                path=os.path.join(BASE_DIR, "erros", f"falha_confirmar_publicacao_{ts}.png"),
                                full_page=True)
                        except Exception:
                            pass
                        if erro_tela:
                            self.log(f"🛑 Mensagem exibida pelo Facebook: {erro_tela}")
                        raise RuntimeError(
                            "Botão 'Publicar' foi clicado, mas o Facebook não "
                            "confirmou a publicação após 35s (ainda na tela de "
                            f"criação: {page.url[:80]})"
                            + (f" — mensagem na tela: {erro_tela}" if erro_tela else "")
                        )
                    # Caso raro: a URL mudou em algum momento mas não bateu com
                    # nenhuma das condições acima — segue com a última URL vista.
                    url_publicado = page.url

                # Extrai listing_id da URL
                fb_listing_id = ""
                try:
                    m = _re.search(r'/item/(\d+)', url_publicado)
                    if m:
                        fb_listing_id = m.group(1)
                except Exception:
                    pass

                self.log(f"✅ Publicado com sucesso!")
                return fotos, url_publicado, fb_listing_id

            # ── Tenta botão Avançar / Next / Continuar ──────────────────
            loc_av = self._find_first_visible(page, [
                {"kind": "role", "role": "button", "value": "Avançar"},
                {"kind": "role", "role": "button", "value": "Next"},
                {"kind": "role", "role": "button", "value": "Continuar"},
                {"kind": "role", "role": "button", "value": "Continue"},
                {"kind": "css",  "value": 'button[name="Next"]'},
                {"kind": "css",  "value": 'button[name="Avançar"]'},
            ], timeout_ms=3500)

            if loc_av:
                # Verifica se está habilitado
                try:
                    desabilitado = loc_av.get_attribute("disabled") is not None or \
                                   loc_av.get_attribute("aria-disabled") == "true"
                    if desabilitado:
                        self.log(f"⚠️ Botão 'Avançar' desabilitado na etapa {iteracao+1}. "
                                 "Verificando campos obrigatórios...")
                        # Tenta clicar assim mesmo para revelar erros de validação
                        loc_av.click(force=True)
                        time.sleep(1.5)
                        novos_erros = self._verificar_erros_formulario(page)
                        for e in novos_erros[:3]:
                            self.log(f"   ⛔ {e[:80]}")

                        # CORREÇÃO: antes, quando o erro era especificamente
                        # de Condição, o código só ficava clicando Avançar
                        # de novo até esgotar as 8 tentativas — mas nada
                        # nunca tentava CONSERTAR a Condição de novo, então
                        # era fadado a falhar sempre, gastando ~2-3min à toa
                        # em cada tentativa. Agora, na primeira vez que
                        # detecta erro de Condição, tenta re-selecionar
                        # (a lógica de matching foi reforçada e agora tem
                        # um fallback por nível Novo/Usado) antes de
                        # continuar tentando avançar.
                        erro_condicao = any(
                            "condi" in e.lower() or "condition" in e.lower()
                            for e in novos_erros
                        )
                        if erro_condicao and condicao and not condicao_recuperada:
                            condicao_recuperada = True
                            self.log("🔧 Tentando corrigir a Condição de novo...")
                            self._fechar_modais(page)
                            if self._selecionar_condicao_smart(page, condicao):
                                time.sleep(0.8)
                            else:
                                self.log("⚠️ Não consegui corrigir a Condição automaticamente — "
                                         "abortando esta tentativa mais cedo.")
                                self._salvar_diagnostico(page, "condicao_sem_recuperacao")
                                raise RuntimeError(
                                    "Campo 'Condição' inválido e não foi possível corrigir "
                                    "automaticamente. Confira as opções de condição "
                                    "disponíveis para esta categoria no Facebook."
                                )
                        # Não incrementa etapas para dar mais uma chance de corrigir
                        continue
                except Exception:
                    pass
                etapas_navegadas += 1
                self.log(f"➡️ Avançando para etapa {etapas_navegadas + 1}...")
                loc_av.scroll_into_view_if_needed()
                time.sleep(0.4)
                self.human_click(page, loc_av)
                time.sleep(2)
            else:
                # Nenhum dos dois botões encontrado — tira screenshot para diagnóstico
                os.makedirs(os.path.join(BASE_DIR, "erros"), exist_ok=True)
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                try:
                    page.screenshot(path=os.path.join(BASE_DIR, "erros", f"sem_botao_{ts}.png"),
                                    full_page=True)
                    self.log(f"📸 Screenshot diagnóstico: erros/sem_botao_{ts}.png")
                except Exception:
                    pass
                raise RuntimeError(
                    f"Nem 'Avançar' nem 'Publicar' encontrado após {etapas_navegadas} etapas. "
                    f"URL atual: {page.url[:80]}"
                )

        raise RuntimeError(f"Máximo de {max_etapas} etapas atingido sem publicar. "
                           f"URL: {page.url[:80]}")

    def postar_produto(self, page, p):
        """Posta um produto no Facebook Marketplace com lógica resiliente v3."""
        # ── Resolve variações (round-robin por nº de postagens anteriores) ──
        titulo_usar = produto_get_variacao(p, 'titulos_json',    'titulo',   p['id'])
        desc_usar   = produto_get_variacao(p, 'descricoes_json', 'descricao', p['id'])
        tags_usar   = produto_get_variacao(p, 'tags_json',       'tags',      p['id'])

        n_titulos = len(_parse_variacoes(p.get('titulos_json'), p.get('titulo', '')))
        if n_titulos > 1:
            self.log('🔀 Variação de título: "' + titulo_usar[:50] + '"')
        if len(_parse_variacoes(p.get('descricoes_json'), p.get('descricao', ''))) > 1:
            self.log("🔀 Variação de descrição selecionada.")

        # ── 1. Abrir formulário e aguardar estabilizar ────────────────────
        self.log("🌐 Abrindo formulário de criação...")
        page.goto('https://www.facebook.com/marketplace/create/item', timeout=60000)
        self._aguardar_formulario_pronto(page, timeout_s=20)
        self._check_bloqueio(page)
        self._fechar_modais(page)

        # ── 2. Título (obrigatório) ───────────────────────────────────────
        self.log(f"✏️ Preenchendo título: {titulo_usar[:50]}")
        self._preencher_com_retry(page, [
            {"kind": "label", "value": "Título"},
            {"kind": "label", "value": "Title"},
            {"kind": "css",   "value": 'input[placeholder*="ítulo" i]'},
            {"kind": "css",   "value": 'input[placeholder*="itle" i]'},
        ], titulo_usar, "título")
        time.sleep(0.6)

        # ── 3. Preço (obrigatório) ────────────────────────────────────────
        preco_formatado = self._normalizar_preco(p['preco'])
        self.log(f"💰 Preenchendo preço: R$ {preco_formatado}")
        self._preencher_com_retry(page, [
            {"kind": "label", "value": "Preço"},
            {"kind": "label", "value": "Price"},
            {"kind": "css",   "value": 'input[placeholder*="reço" i]'},
            {"kind": "css",   "value": 'input[placeholder*="rice" i]'},
        ], preco_formatado, "preço")
        time.sleep(0.6)

        # ── 4. Categoria (importante — usa método inteligente) ────────────
        if p.get('categoria'):
            self.log(f"📂 Selecionando categoria: {p['categoria']}")
            categoria_ok = self._selecionar_categoria_smart(page, p['categoria'])
            categoria_registrar_resultado(p['categoria'], categoria_ok)
            if not categoria_ok and hasattr(self, "_categorias_com_falha"):
                self._categorias_com_falha.append((p['titulo'], p['categoria']))
            time.sleep(0.8)

        # ── 5. Condição (importante — usa método inteligente) ─────────────
        if p.get('condicao'):
            self.log(f"🏷️ Selecionando condição: {p['condicao']}")
            self._selecionar_condicao_smart(page, p['condicao'])
            time.sleep(0.8)

        # ── 6. Descrição ──────────────────────────────────────────────────
        if desc_usar:
            self.log("📝 Preenchendo descrição...")
            # Tenta revelar o campo se estiver oculto atrás de "Mais detalhes"
            desc_vis = self._find_first_visible(page, [
                {"kind": "label", "value": "Descrição"},
                {"kind": "label", "value": "Description"},
            ], timeout_ms=1500)
            if not desc_vis:
                try:
                    self._safe_click(page, [
                        {"kind": "text", "value": "Mais detalhes"},
                        {"kind": "text", "value": "More details"},
                        {"kind": "text", "value": "Add more details"},
                    ], "abrir mais detalhes")
                    time.sleep(1.2)
                except Exception:
                    pass
            try:
                self._preencher_com_retry(page, [
                    {"kind": "label", "value": "Descrição"},
                    {"kind": "label", "value": "Description"},
                    {"kind": "css",   "value": 'textarea[placeholder*="escrição" i]'},
                    {"kind": "css",   "value": 'textarea[placeholder*="escription" i]'},
                ], desc_usar, "descrição", tentativas=2)
            except Exception as e:
                self.log(f"⚠️ Descrição não preenchida: {str(e)[:60]}")
            time.sleep(0.6)

        # ── 7. Fotos (memória de uso + upload robusto) ────────────────────
        # CORREÇÃO: lê do snapshot self._cfg em vez do widget Tkinter direto
        # (esta função roda na thread de automação, não na thread principal).
        try:
            limite = max(1, min(20, int(self._cfg.get("limite_fotos", "10") or 10)))
        except Exception:
            limite = 10
        fotos = self._selecionar_fotos_disponiveis(p['id'], p['pasta_fotos'], limite)
        if len(fotos) > limite:
            fotos = fotos[:limite]
        fotos = self._upload_fotos_smart(page, fotos)

        # ── 8. Tags ───────────────────────────────────────────────────────
        if tags_usar:
            try:
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                time.sleep(0.8)
                loc_tags = self._find_first_visible(page, [
                    {"kind": "label", "value": "Etiquetas de produto"},
                    {"kind": "label", "value": "Product tags"},
                    {"kind": "label", "value": "Tags"},
                    {"kind": "css",   "value": 'input[placeholder*="tiqueta" i]'},
                    {"kind": "css",   "value": 'input[placeholder*="tag" i]'},
                ], timeout_ms=2000)
                if loc_tags:
                    loc_tags.scroll_into_view_if_needed()
                    self.human_type(loc_tags, tags_usar)
                    self.log(f"🏷️ Tags: {tags_usar[:40]}")
                else:
                    self.log("⚠️ Campo de tags não encontrado — continuando.")
            except Exception:
                self.log("⚠️ Campo de tags não disponível — continuando.")

        # ── 9. Opções de envio ────────────────────────────────────────────
        opcoes_marcar = []
        if self._cfg.get("meetup"):   opcoes_marcar += ["Encontro público", "Public meetup"]
        if self._cfg.get("retirada"): opcoes_marcar += ["Retirada",         "Pickup"]
        if self._cfg.get("entrega"):  opcoes_marcar += ["Entrega",          "Drop-off", "Shipping"]

        if opcoes_marcar:
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            time.sleep(0.8)
            for opcao in opcoes_marcar:
                try:
                    cb = self._find_first_visible(page, [
                        {"kind": "role", "role": "checkbox", "value": opcao},
                    ], timeout_ms=1200)
                    if cb:
                        try:
                            if not cb.is_checked(timeout=400):
                                cb.scroll_into_view_if_needed()
                                self.human_click(page, cb)
                                time.sleep(0.4)
                        except Exception:
                            cb.scroll_into_view_if_needed()
                            self.human_click(page, cb)
                            time.sleep(0.4)
                except Exception:
                    continue

        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        time.sleep(1)

        # ── 10. Navegar etapas e publicar ─────────────────────────────────
        marcar_grupos_auto = bool(self._cfg.get("grupos_auto"))
        try:
            limite_grupos = max(0, min(20, int(self._cfg.get("limite_grupos", "20") or 20)))
        except Exception:
            limite_grupos = 20

        return self._navegar_e_publicar(page, titulo_usar, fotos,
                                        marcar_grupos_auto, limite_grupos,
                                        condicao=p.get('condicao'))

    def _obter_nome_grupo(self, page, checkbox):
        """Tenta descobrir o nome do grupo associado a um checkbox da lista
        de cross-post. O Facebook não expõe isso de um jeito único, então
        tentamos várias estratégias em ordem até uma funcionar."""
        # 1) aria-label direto no próprio checkbox
        try:
            nome = checkbox.get_attribute("aria-label")
            if nome and nome.strip():
                return nome.strip()
        except Exception:
            pass
        # 2) aria-labelledby apontando pra outro elemento com o texto
        try:
            ref_id = checkbox.get_attribute("aria-labelledby")
            if ref_id:
                alvo = page.locator(f'[id="{ref_id.split(" ")[0]}"]').first
                txt = alvo.inner_text(timeout=400)
                if txt and txt.strip():
                    return txt.strip()
        except Exception:
            pass
        # 3) sobe alguns níveis de ancestral procurando um bloco de texto
        #    (a linha inteira do grupo na lista, com nome + nº de membros)
        for niveis in (3, 4, 5, 6):
            try:
                bloco = checkbox.locator(f"xpath=ancestor::div[{niveis}]").first
                txt = bloco.inner_text(timeout=400)
                if txt and txt.strip():
                    # A primeira linha não-vazia costuma ser o nome do grupo
                    primeira_linha = next(
                        (l.strip() for l in txt.split("\n") if l.strip()), "")
                    if primeira_linha:
                        return primeira_linha
            except Exception:
                continue
        return ""

    def _marcar_todos_grupos(self, page, limite=20, palavras_bloqueadas=None,
                              palavras_permitidas=None):
        """Percorre os checkboxes de cross-post do Facebook e marca os grupos
        elegíveis.

        Se `palavras_permitidas` tiver algo, o grupo só é marcado quando o
        nome dele contém pelo menos uma dessas palavras (lista de permissão —
        ex.: 'venda', 'rolinho', 'classificados', 'compra e venda pelotas').
        Sem isso, o app postaria em qualquer grupo do Facebook em que a conta
        estiver, inclusive grupos sem nada a ver com anúncios.
        `palavras_bloqueadas` continua funcionando como um segundo filtro:
        mesmo que o grupo bata com a lista de permissão, se o nome também
        contiver uma palavra bloqueada ele é pulado.
        """
        palavras_bloqueadas = palavras_bloqueadas or []
        palavras_permitidas = palavras_permitidas or []
        marcados = 0
        pulados_bloqueio = 0
        pulados_fora_lista = 0
        nomes_pulados = []
        try:
            checkboxes = page.get_by_role("checkbox").all()
        except Exception:
            checkboxes = []
        for cb in checkboxes:
            if marcados >= limite:
                break
            try:
                if cb.is_checked(timeout=400):
                    continue

                if palavras_bloqueadas or palavras_permitidas:
                    nome_grupo = self._obter_nome_grupo(page, cb)
                    nome_norm = _normalizar_texto(nome_grupo)

                    if palavras_bloqueadas and nome_norm and \
                            any(p in nome_norm for p in palavras_bloqueadas):
                        pulados_bloqueio += 1
                        nomes_pulados.append(nome_grupo)
                        continue

                    if palavras_permitidas:
                        # Sem nome legível não dá pra confirmar que o grupo é
                        # de vendas — no modo allowlist, na dúvida, não marca.
                        if not nome_norm or not any(p in nome_norm for p in palavras_permitidas):
                            pulados_fora_lista += 1
                            continue

                cb.scroll_into_view_if_needed()
                self.human_click(page, cb)
                marcados += 1
                time.sleep(0.4)
            except Exception:
                continue
        if marcados:
            self.log(f"👥 {marcados} grupo(s) selecionado(s).")
        if pulados_bloqueio:
            amostra = ", ".join(nomes_pulados[:3])
            if len(nomes_pulados) > 3:
                amostra += f" (+{len(nomes_pulados) - 3})"
            self.log(f"🚫 {pulados_bloqueio} grupo(s) pulado(s) por palavra bloqueada: {amostra}")
        if pulados_fora_lista:
            self.log(f"⏭️ {pulados_fora_lista} grupo(s) pulado(s) por não bater com "
                     f"a lista de palavras permitidas.")
        return marcados

    # ════════════════════════════════════════════════════════════════════
    # LOOP PRINCIPAL — POSTAGEM
    # ════════════════════════════════════════════════════════════════════
    def run_logic(self, ids_selecionados):
        """Wrapper: garante que o lock do navegador seja sempre liberado,
        mesmo se a função interna retornar antecipadamente ou lançar erro."""
        self._browser_lock.acquire()
        try:
            self._run_logic_corpo(ids_selecionados)
        finally:
            self._browser_lock.release()

    def _run_logic_corpo(self, ids_selecionados):
        """Loop principal de postagem com retry automático por produto."""
        sucessos, falhas, pulados = 0, 0, 0
        self._categorias_com_falha = []  # [(titulo, categoria), ...] — pra avisar no resumo final
        MAX_RETRY_POR_PRODUTO = 2   # tenta até 2x antes de desistir do produto
        browser = None

        # Checagem/instalação do Chromium ANTES de abrir o navegador. Antes,
        # se o Chromium não estivesse instalado nesta máquina, a automação
        # só descobria isso na hora de abrir o navegador — normalmente já
        # com o usuário achando que a postagem estava em andamento — e
        # falhava com um erro técnico difícil de entender. Agora resolvemos
        # (ou avisamos com clareza) antes de sequer começar.
        if not self._chromium_instalado():
            self.log("⏳ Componente do navegador (Chromium) ainda não instalado "
                      "nesta máquina — instalando automaticamente antes de continuar "
                      "(só acontece uma vez, pode levar alguns minutos)...")
            chromium_ok, chromium_msg = self._checar_ou_instalar_chromium()
            if not chromium_ok:
                self.log(f"❌ Não foi possível preparar o navegador ({chromium_msg}). "
                          "Automação cancelada — verifique sua internet e tente de novo.")
                self.after(0, lambda: ui_aviso(
                    self, "Não foi possível iniciar",
                    "O programa precisa instalar um componente do navegador "
                    "(Chromium) antes de postar, e essa instalação automática "
                    f"falhou ({chromium_msg}).\n\nVerifique sua internet e tente "
                    "novamente. Se persistir, reinicie o programa.", tipo="erro"))
                self._reset_botoes()
                return

        with PLAYWRIGHT_LOCK, sync_playwright() as p:
            try:
                browser, page = self._abrir_browser_logado(p)
                if page is None:
                    self.log("⚠️ Automação interrompida antes do login.")
                    self._reset_botoes()
                    return

                total = len(ids_selecionados)
                for i, pid in enumerate(ids_selecionados):
                    if not self.running: break
                    prod = db_get_by_id(pid)
                    if not prod:
                        self.log(f"⚠️ Produto #{pid} não encontrado no banco — pulando.")
                        pulados += 1
                        continue

                    self.log(f"\n📦 ({i+1}/{total}) Postando: {prod['titulo']}")
                    self._mostrar_progresso(i + 1, total, prod['titulo'])

                    # Checagem rápida ANTES de gastar tentativas: se a pasta de
                    # fotos sumiu (pasta movida/renomeada/apagada) ou está
                    # vazia, não adianta tentar 2x — o Facebook exige ao menos
                    # uma foto pra publicar. Pula direto pro próximo produto
                    # com um aviso claro, em vez de queimar minutos em retries
                    # fadados a falhar do mesmo jeito.
                    pasta_prod = prod.get('pasta_fotos')
                    if not pasta_prod or not os.path.isdir(pasta_prod):
                        self.log(f"⏭️ Pulando '{prod['titulo'][:40]}' — a pasta de fotos "
                                 f"cadastrada não existe mais (movida, renomeada ou apagada). "
                                 f"Edite o produto e escolha a pasta de novo.")
                        pulados += 1
                        continue
                    if self._contar_fotos(pasta_prod) == 0:
                        self.log(f"⏭️ Pulando '{prod['titulo'][:40]}' — a pasta de fotos "
                                 f"está vazia (nenhuma imagem .jpg/.png/.webp dentro dela).")
                        pulados += 1
                        continue

                    ok = False
                    ultimo_erro = ""
                    ultimo_erro_amigavel = ""
                    for tentativa in range(1, MAX_RETRY_POR_PRODUTO + 1):
                        if not self.running: break
                        try:
                            if tentativa > 1:
                                self.log(f"🔁 Tentativa {tentativa}/{MAX_RETRY_POR_PRODUTO} "
                                         f"para '{prod['titulo'][:40]}'...")
                                # Volta para a página inicial para limpar estado
                                try:
                                    page.goto('https://www.facebook.com/', timeout=30000)
                                    time.sleep(3)
                                except Exception:
                                    pass

                            fotos_usadas, url_pub, fb_id = self.postar_produto(page, prod)

                            if self.dry_run:
                                self.log(f"🧪 Teste OK: '{prod['titulo']}' — banco não alterado.")
                                sucessos += 1
                            else:
                                db_registrar_postagem(pid, fotos_usadas, url_pub, fb_id)
                                db_marcar_postado(pid)
                                self.log(f"✅ Publicado: {prod['titulo']}")
                                if url_pub:
                                    self.log(f"🔗 URL: {url_pub}")
                                sucessos += 1
                                config_incrementar("stat_sucessos")
                                self.after(0, self.renderizar_lista_produtos)
                                self.after(0, self.renderizar_lista_anuncios)
                            ok = True
                            break   # sucesso — não precisa retry

                        except Exception as e:
                            ultimo_erro_amigavel, ultimo_erro = humanizar_erro(e)
                            self.log(f"⚠️ Tentativa {tentativa} falhou: {ultimo_erro_amigavel}")
                            # Screenshot diagnóstico em cada falha
                            os.makedirs(os.path.join(BASE_DIR, "erros"), exist_ok=True)
                            try:
                                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                                page.screenshot(
                                    path=os.path.join(BASE_DIR, "erros", f"erro_{pid}_t{tentativa}_{ts}.png"),
                                    full_page=True
                                )
                            except Exception:
                                pass
                            if tentativa < MAX_RETRY_POR_PRODUTO:
                                espera = 8 * tentativa
                                self.log(f"⏳ Aguardando {espera}s antes de tentar novamente...")
                                time.sleep(espera)

                    if not ok:
                        falhas += 1
                        if not self.dry_run:
                            config_incrementar("stat_falhas")
                        self.log(f"❌ Produto '{prod['titulo'][:50]}' falhou após "
                                 f"{MAX_RETRY_POR_PRODUTO} tentativas: {ultimo_erro_amigavel}")
                        self.log(f"    🔧 detalhe técnico: {ultimo_erro[:200]}")

                    if i < total - 1 and self.running:
                        pausa = random.randint(20, 45)
                        self.log(f"⏳ Pausa de {pausa}s antes do próximo produto...")
                        time.sleep(pausa)

            except Exception as e:
                self.log_erro("Erro crítico na automação", e)
            finally:
                if browser:
                    try: browser.close()
                    except Exception: pass

        resumo_extra = f"  ⏭️ {pulados} pulados" if pulados else ""
        if self.dry_run:
            self.log(f"\n🧪 Teste concluído — ✅ {sucessos} OK  ❌ {falhas} falha(s){resumo_extra}")
            self.log("🧪 Nenhum anúncio foi publicado. Screenshots em pasta 'testes/'.")
            titulo_resumo = "Teste concluído"
            msg_resumo = (f"🧪 Modo Teste — {sucessos} produto(s) testado(s) com sucesso, "
                          f"{falhas} falha(s).\nNenhum anúncio foi publicado de verdade.")
        else:
            self.log(f"\n🏁 Concluído — ✅ {sucessos} publicados  ❌ {falhas} falha(s){resumo_extra}")
            titulo_resumo = "Automação concluída"
            msg_resumo = f"✅ {sucessos} anúncio(s) publicado(s).\n❌ {falhas} falha(s)."
        if pulados:
            msg_resumo += f"\n⏭️ {pulados} produto(s) pulado(s) (veja o motivo no log)."

        # Avisa de forma bem visível quando a categoria não pôde ser
        # selecionada — o anúncio ainda foi publicado, mas pode ter caído
        # numa categoria padrão/errada do Facebook. Antes isso só ficava
        # escondido no meio do log; agora aparece também no resumo final,
        # pra ninguém descobrir só quando o anúncio já estiver no ar.
        categorias_falhas = getattr(self, "_categorias_com_falha", [])
        if categorias_falhas:
            self.log(f"\n⚠️ {len(categorias_falhas)} produto(s) publicados sem conseguir "
                     f"marcar a categoria certa:")
            for titulo_prod, cat_prod in categorias_falhas:
                self.log(f"   • {titulo_prod[:40]} → categoria \"{cat_prod}\"")
            nomes_resumidos = "\n".join(
                f"• {t[:35]} (\"{c}\")" for t, c in categorias_falhas[:6])
            if len(categorias_falhas) > 6:
                nomes_resumidos += f"\n… e mais {len(categorias_falhas) - 6}."
            msg_resumo += (f"\n\n⚠️ {len(categorias_falhas)} produto(s) publicado(s) sem "
                           f"conseguir marcar a categoria certa — talvez tenham caído numa "
                           f"categoria diferente da desejada no Facebook:\n{nomes_resumidos}\n"
                           f"Vale conferir manualmente e corrigir se precisar.")

        if falhas == 0 and not categorias_falhas:
            tipo_resumo = "sucesso"
        elif sucessos or (falhas == 0 and categorias_falhas):
            tipo_resumo = "aviso"
        else:
            tipo_resumo = "erro"
        self._notificar_som()
        self.after(0, lambda: ui_aviso(self, titulo_resumo, msg_resumo, tipo=tipo_resumo))
        self._reset_botoes()

    def _notificar_som(self):
        """Toca um som simples ao fim da automação — o usuário costuma
        minimizar a janela e só voltar quando algo chama atenção. Nunca
        deve travar nem derrubar o app se o som falhar por qualquer
        motivo (ex.: sistema sem placa de som, biblioteca ausente)."""
        try:
            if platform.system() == "Windows":
                import winsound
                winsound.MessageBeep()
            else:
                sys.stdout.write("\a")
                sys.stdout.flush()
        except Exception:
            pass

    # ════════════════════════════════════════════════════════════════════
    # 2.5 VERIFICAÇÃO DE ANÚNCIOS (detecta exclusão manual no Facebook)
    # ════════════════════════════════════════════════════════════════════
    def _verificar_anuncio_no_facebook(self, page, url_alvo, titulo=""):
        """Navega até a URL do anúncio e determina se ele ainda existe no
        Facebook. Centraliza a mesma lógica usada tanto na verificação
        manual de anúncios quanto na coleta de métricas — antes só a
        primeira detectava exclusão; a coleta de métricas simplesmente
        tentava ler números de uma página de "anúncio não encontrado" e
        gravava zeros, sem perceber que o anúncio tinha sido apagado.

        Retorna uma tupla (existe, motivo):
          - existe = True  -> confirmado ativo (nenhum sinal de remoção e/ou
                                o título do produto foi encontrado na página)
          - existe = False -> confirmado removido/excluído (HTTP 404 ou
                                texto da página indica remoção)
          - existe = None  -> inconclusivo (erro de rede, timeout, página
                                carregou parcialmente etc.) — trate como
                                "não dá pra saber agora", não mude o status
                                do anúncio nem descarte dados por causa disso.
        """
        try:
            response = page.goto(url_alvo, timeout=30000, wait_until="domcontentloaded")
            time.sleep(2.5)
            self._check_bloqueio(page)

            status_http = response.status if response else 0
            if status_http == 404:
                return False, "HTTP 404"

            try:
                texto = page.inner_text("body", timeout=5000).lower()
            except Exception:
                texto = ""

            if any(s in texto for s in self._SINAIS_ANUNCIO_REMOVIDO):
                return False, "sinal de remoção no texto da página"

            if titulo:
                titulo_norm = re.sub(r'\s+', ' ', titulo.lower()).strip()
                if titulo_norm[:20] in texto:
                    return True, "título encontrado na página"

            if not texto:
                return None, "página não carregou conteúdo legível"

            # Nem sinal de remoção nem confirmação pelo título — inconclusivo.
            # Ex.: página carregou parcialmente, ou o título mudou depois de
            # editado manualmente no Facebook.
            return None, "página inconclusiva"

        except Exception as e:
            return None, f"erro ao verificar: {str(e)[:80]}"

    def iniciar_verificacao_anuncios(self):
        """Dispara a verificação em background e atualiza a lista ao final.

        Resolve o caso em que o usuário excluiu um anúncio manualmente pelo
        Facebook: o banco local continua marcando como 'Ativo' até que essa
        verificação confirme que o anúncio não existe mais na lista
        'you/selling' e corrija o status para 'Removido'.
        """
        if self.running:
            ui_aviso(self, "Aguarde", "Já existe uma operação em andamento.", tipo="aviso")
            return
        self._capturar_config_automacao()
        threading.Thread(target=self._run_verificar_anuncios, daemon=True).start()

    def _run_verificar_anuncios(self):
        """Wrapper: garante liberação do lock do navegador e o reset do
        estado da UI (self.running / botões) mesmo em retornos antecipados
        ou erros dentro da verificação.

        CORREÇÃO: antes, _reset_botoes() era chamado só no final do corpo
        da função, DEPOIS do bloco 'with sync_playwright()'. Qualquer
        'return' antecipado ali dentro (ex.: sem anúncios ativos, sem
        login) pulava essa chamada e deixava self.running=True para
        sempre, travando o botão de postar. Agora o reset acontece aqui,
        no finally do wrapper, então sempre roda."""
        self._browser_lock.acquire()
        try:
            self._run_verificar_anuncios_corpo()
        finally:
            self._browser_lock.release()
            self._reset_botoes()

    def _run_verificar_anuncios_corpo(self):
        """Verifica se cada anúncio ativo ainda existe no Facebook.

        Estratégia principal: navega diretamente para a URL de cada anúncio
        (ou constrói a URL a partir do fb_listing_id) e detecta se a página
        indica que o item foi removido/não encontrado.

        Essa abordagem é muito mais confiável do que tentar ler a lista
        'you/selling', que depende de seletores CSS frágeis que o Facebook
        altera com frequência, causando falhas silenciosas de leitura.

        Fallback para anúncios sem URL/ID: usa a lista 'you/selling' apenas
        nesses casos, com múltiplos seletores para maior resiliência.
        """
        import re as _re
        self.running = True
        self.after(0, lambda: self.btn_start.configure(state="disabled"))
        browser = None
        with PLAYWRIGHT_LOCK, sync_playwright() as p:
            try:
                ativas = db_get_postagens_ativas()
                if not ativas:
                    self.log("🔄 Nenhum anúncio ativo no banco para verificar.")
                    return

                self.log(f"🔄 Verificando {len(ativas)} anúncio(s) ativo(s) no Facebook...")

                browser, page = self._abrir_browser_logado(p)
                if page is None:
                    self.log("⚠️ Verificação interrompida — sem login.")
                    return

                # Separa anúncios com URL/ID conhecidos dos sem referência
                com_url   = []  # (post, url_alvo)
                sem_url   = []  # post (sem URL nem fb_id)
                for post in ativas:
                    fb_id = (post.get('fb_listing_id') or '').strip()
                    url   = (post.get('url_anuncio')   or '').strip()

                    # Tenta extrair fb_id da URL salva caso não exista separado
                    if not fb_id and url:
                        m = _re.search(r'/item/([\d]+)', url)
                        if m:
                            fb_id = m.group(1)

                    if fb_id:
                        url_alvo = url or f"https://www.facebook.com/marketplace/item/{fb_id}/"
                        com_url.append((post, url_alvo, fb_id))
                    elif url:
                        com_url.append((post, url, ''))
                    else:
                        sem_url.append(post)

                self.log(f"   📌 {len(com_url)} com URL conhecida | "
                         f"{len(sem_url)} sem referência (usará lista)")

                removidos = 0

                # ── Estratégia 1: verificar via URL direta ────────────────────
                # Navega para a página do anúncio e usa o detector compartilhado
                # (_verificar_anuncio_no_facebook) — a mesma lógica usada na
                # coleta de métricas, pra garantir que os dois lugares
                # concordem sobre o que é "removido" vs "ativo" vs "inconclusivo".
                for post, url_alvo, fb_id in com_url:
                    titulo = (post.get('titulo') or f"#{post['id']}").strip()
                    try:
                        self.log(f"   🔍 Verificando: {titulo[:35]}...")
                        existe, motivo = self._verificar_anuncio_no_facebook(page, url_alvo, titulo)

                        if existe is False:
                            db_marcar_removido(post['id'])
                            removidos += 1
                            self.log(f"   🗑 '{titulo[:40]}' não existe mais no Facebook "
                                     f"({motivo}) — marcado como Removido.")
                        elif existe is True:
                            self.log(f"   ✅ '{titulo[:35]}' — anúncio ativo.")
                        else:
                            self.log(f"   ⚠️ '{titulo[:35]}' — {motivo}, "
                                     f"mantendo como Ativo por segurança.")

                    except Exception as e:
                        self.log(f"   ⚠️ Erro ao verificar '{titulo[:30]}': "
                                 f"{str(e)[:80]} — mantendo como Ativo.")

                    time.sleep(random.randint(3, 7))

                # ── Estratégia 2: fallback para anúncios sem URL ──────────────
                # Apenas para posts que não têm URL nem fb_listing_id salvo.
                # Usa a lista 'you/selling' com múltiplos seletores de título
                # para máxima resiliência contra mudanças de CSS do Facebook.
                if sem_url:
                    self.log(f"   🔄 Verificando {len(sem_url)} anúncio(s) sem URL "
                             f"via lista 'you/selling'...")
                    try:
                        page.goto('https://www.facebook.com/marketplace/you/selling',
                                  timeout=60000)
                        self._check_bloqueio(page)
                        time.sleep(3)

                        titulos_na_pagina = self._coletar_titulos_lista(page)

                        if not titulos_na_pagina:
                            self.log("   ⚠️ Não foi possível ler a lista — "
                                     "anúncios sem URL mantidos como Ativo.")
                        else:
                            for post in sem_url:
                                titulo = (post.get('titulo') or '').strip()
                                titulo_low = _re.sub(r'\s+', ' ',
                                                     titulo.lower()).strip()
                                encontrado = any(
                                    titulo_low in t or t in titulo_low
                                    for t in titulos_na_pagina
                                )
                                if not encontrado:
                                    db_marcar_removido(post['id'])
                                    removidos += 1
                                    self.log(f"   🗑 '{titulo[:40]}' não está na "
                                             f"lista — marcado como Removido.")
                                else:
                                    self.log(f"   ✅ '{titulo[:35]}' — encontrado "
                                             f"na lista.")
                    except Exception as e:
                        self.log(f"   ⚠️ Erro no fallback de lista: "
                                 f"{str(e)[:80]}")

                if removidos:
                    self.log(f"✅ Verificação concluída — {removidos} anúncio(s) "
                             f"atualizado(s) para 'Removido'.")
                else:
                    self.log("✅ Verificação concluída — todos os anúncios ativos "
                             "ainda existem no Facebook.")

            except Exception as e:
                self.log_erro("Erro na verificação de anúncios", e)
            finally:
                if browser:
                    try: browser.close()
                    except Exception: pass
        self.after(0, self.renderizar_lista_anuncios)
        self.after(0, self.renderizar_lista_produtos)
        # (self._reset_botoes() agora é chamado pelo wrapper _run_verificar_anuncios,
        # que garante execução mesmo em retornos antecipados — ver correção acima)

    def _coletar_titulos_lista(self, page, max_scrolls=5):
        """Coleta títulos dos anúncios na lista 'you/selling'.

        Usa múltiplos seletores em ordem de preferência para ser resistente
        a mudanças de CSS do Facebook. Retorna lista de títulos em minúsculo.

        Diferente do método anterior (_coletar_ids_clicando_cards), este
        NÃO tenta clicar nos cards nem capturar IDs — é mais rápido e menos
        sujeito a falhas. É usado apenas como fallback para anúncios que não
        têm URL salva no banco.
        """
        import re as _re

        # Seletores em ordem de confiabilidade — o Facebook muda classes CSS
        # constantemente, por isso tentamos vários antes de desistir.
        SELETORES_TITULO = [
            # Links com href para /marketplace/item/ — mais confiável quando existem
            'a[href*="/marketplace/item/"]',
            # Spans com line-clamp (classe utilitária do FB — pode mudar)
            'span[style*="line-clamp"]',
            'span.x1lliihq[style*="line-clamp"]',
            # Qualquer span dentro de um link de marketplace
            'a[href*="/marketplace/"] span',
        ]

        titulos = []
        vistos  = set()

        for _ in range(max_scrolls):
            for seletor in SELETORES_TITULO:
                try:
                    elementos = page.locator(seletor).all()
                    for el in elementos:
                        try:
                            texto = el.inner_text(timeout=500).strip()
                        except Exception:
                            # Para links <a>, tenta o atributo aria-label
                            try:
                                texto = el.get_attribute("aria-label") or ""
                                texto = texto.strip()
                            except Exception:
                                continue

                        if not texto or len(texto) < 3 or texto in vistos:
                            continue
                        vistos.add(texto)
                        titulo_norm = _re.sub(r'\s+', ' ', texto.lower()).strip()
                        titulos.append(titulo_norm)
                except Exception:
                    continue

            # Rola para baixo para carregar mais cards
            altura_antes = page.evaluate("document.body.scrollHeight")
            page.mouse.wheel(0, 2500)
            time.sleep(1.8)
            altura_depois = page.evaluate("document.body.scrollHeight")
            if altura_depois == altura_antes:
                break  # chegou ao fim da lista

        return titulos

    # ════════════════════════════════════════════════════════════════════
    # 3. REMOÇÃO DE ANÚNCIO
    # ════════════════════════════════════════════════════════════════════
    def _run_remover(self, postagem_id):
        """Wrapper: garante o lock do navegador e o reset do estado da UI
        mesmo em retornos antecipados/erros.

        CORREÇÃO 1: esta função não adquiria self._browser_lock antes —
        diferente de todas as outras rotinas que abrem o navegador
        (postagem, renovação, verificação, métricas). Sem o
        lock, uma remoção podia rodar ao mesmo tempo que outra operação
        usando o mesmo perfil persistente, o que o próprio comentário do
        lock (na criação de self._browser_lock) descreve como causa de
        instabilidade de sessão no Facebook.
        CORREÇÃO 2: _reset_botoes() era chamado só no final do corpo,
        depois do 'with sync_playwright()'. Um 'return' antecipado ali
        dentro (sem login, postagem não encontrada) pulava essa chamada e
        deixava self.running=True para sempre. Agora o reset acontece no
        finally deste wrapper, que sempre executa.
        """
        self._browser_lock.acquire()
        try:
            self._run_remover_corpo(postagem_id)
        finally:
            self._browser_lock.release()
            self._reset_botoes()

    def _run_remover_corpo(self, postagem_id):
        self.running = True
        self.after(0, lambda: self.btn_start.configure(state="disabled"))
        browser = None
        with PLAYWRIGHT_LOCK, sync_playwright() as p:
            try:
                browser, page = self._abrir_browser_logado(p)
                if page is None:
                    self.log("⚠️ Remoção interrompida — sem login.")
                    return

                with db_conn() as conn:
                    row = conn.execute(
                        "SELECT p.*, pr.titulo FROM postagens p "
                        "JOIN produtos pr ON p.produto_id=pr.id "
                        "WHERE p.id=?", (postagem_id,)
                    ).fetchone()
                post = dict(row) if row else None

                if not post:
                    self.log("❌ Postagem não encontrada no banco.")
                    return

                titulo   = post.get('titulo', '')
                fb_id    = post.get('fb_listing_id', '')
                url_alvo = post.get('url_anuncio', '')

                # Extrai o fb_id da url salva, se ainda não tivermos um.
                if not fb_id and url_alvo:
                    import re as _re
                    m = _re.search(r'/item/([\d]+)', url_alvo)
                    if m:
                        fb_id = m.group(1)

                # O Facebook não expõe mais uma página de edição isolada em
                # /marketplace/item/<id>/edit/ (dá "página não encontrada").
                # O fluxo real é: abrir a lista de anúncios do usuário
                # (you/selling), localizar o CARD do anúncio certo na lista
                # e clicar no "..." daquele card específico — igual ao fluxo
                # manual mostrado nas screenshots.
                url_lista = 'https://www.facebook.com/marketplace/you/selling'

                self.log(f"🗑 Removendo anúncio #{postagem_id} ({titulo[:30]})...")
                self.log(f"   🔗 Acessando: {url_lista}")

                page.goto(url_lista, timeout=60000)
                time.sleep(4)
                self._check_bloqueio(page)

                removido = self._tentar_remover_classificado(
                    page, fb_id, titulo, url_alvo)

                if removido:
                    db_marcar_removido(postagem_id)
                    self.log(f"✅ Anúncio #{postagem_id} ({titulo[:30]}) removido com sucesso.")
                    self.after(0, self.renderizar_lista_anuncios)
                    self.after(0, self.renderizar_lista_produtos)
                else:
                    url_ref = url_alvo or (f"https://www.facebook.com/marketplace/item/{fb_id}/" if fb_id else url_lista)
                    self.log(f"⚠️ Não foi possível remover automaticamente.")
                    self.log(f"   Acesse manualmente: {url_ref}")

            except Exception as e:
                self.log_erro("Erro na remoção do anúncio", e)
            finally:
                if browser:
                    try: browser.close()
                    except Exception: pass
        # (self._reset_botoes() agora é chamado pelo wrapper _run_remover,
        # que garante execução mesmo em retornos antecipados — ver acima)

    def _tentar_remover_classificado(self, page, fb_id_esperado="", titulo_esperado="",
                                      url_anuncio=""):
        """
        Remove o anúncio a partir da lista 'Seus classificados' (you/selling).

        A screenshot do usuário confirma que os botões de ação — incluindo
        o "..." — ficam renderizados diretamente em cada linha da listagem,
        sempre visíveis (não são overlay que aparece só no hover).

        O desafio é localizar o card CERTO e clicar no "..." DAQUELE card,
        já que há vários na mesma página.

        Estratégia de localização do card (em ordem de confiabilidade):
          A) Pelo fb_id: procura <a href> contendo /marketplace/item/<fb_id>
             e sobe até o container que tem os botões de ação.
          B) Pelo título: usa get_by_text e sobe no DOM da mesma forma.

        O bot já deve estar em 'you/selling' quando este método é chamado.
        """

        # ── helpers internos ─────────────────────────────────────────────────
        def _encontrar_btn_tres_pontos_js(anchor_locator):
            """Dado um locator (link ou título), usa JS para subir no DOM e
            encontrar o botão '...' do card correspondente.

            Prefere botões com aria-label contendo 'opç' ou 'option'.
            Caso não haja, pega o último button/role=button do container.
            Retorna um ElementHandle (compatível com human_click e .click()).
            """
            try:
                el = anchor_locator.element_handle(timeout=3000)
                if not el:
                    return None

                btn_handle = page.evaluate_handle("""(el) => {
                    let node = el;
                    for (let i = 0; i < 12; i++) {
                        node = node.parentElement;
                        if (!node) return null;
                        const btns = Array.from(node.querySelectorAll(
                            'button, [role="button"]'
                        ));
                        if (btns.length >= 2) {
                            // Prefere o botão com aria-label de opções ("...")
                            const opcoes = btns.find(b => {
                                const lbl = (b.getAttribute('aria-label') || '').toLowerCase();
                                return lbl.includes('op') || lbl.includes('mais') || lbl.includes('more');
                            });
                            return opcoes || btns[btns.length - 1];
                        }
                    }
                    return null;
                }""", el)

                if btn_handle:
                    elem = btn_handle.as_element()
                    if elem:
                        return elem
            except Exception:
                pass
            return None

        def _executar_exclusao(btn_tres_pontos):
            """Clica no "...", escolhe Excluir e confirma. Retorna True/False."""
            self.human_click(page, btn_tres_pontos)
            time.sleep(1.5)

            excluir = self._find_first_visible(page, [
                {"kind": "text",  "value": "Excluir classificado"},
                {"kind": "text",  "value": "Delete listing"},
                {"kind": "role",  "role": "menuitem", "value": "Excluir classificado"},
                {"kind": "role",  "role": "menuitem", "value": "Delete listing"},
                {"kind": "text",  "value": "Excluir"},
                {"kind": "text",  "value": "Delete"},
                {"kind": "role",  "role": "menuitem", "value": "Excluir"},
                {"kind": "role",  "role": "menuitem", "value": "Delete"},
            ], timeout_ms=5000)

            if not excluir:
                self.log("   ❌ Opção 'Excluir' não apareceu no menu.")
                try: page.keyboard.press("Escape")
                except Exception: pass
                return False

            self.human_click(page, excluir)
            time.sleep(2)

            confirmar = self._find_first_visible(page, [
                {"kind": "role", "role": "button", "value": "Excluir"},
                {"kind": "role", "role": "button", "value": "Delete"},
                {"kind": "role", "role": "button", "value": "Confirmar"},
                {"kind": "role", "role": "button", "value": "Confirm"},
                {"kind": "css",  "value": '[data-testid="confirm-dialog-confirm-button"]'},
            ], timeout_ms=6000)

            if confirmar:
                self.human_click(page, confirmar)
                time.sleep(4)
                self.log("   ✅ Confirmação clicada.")
            else:
                self.log("   ℹ️ Sem diálogo de confirmação — exclusão imediata.")

            return True

        # ════════════════════════════════════════════════════════════════════
        # Passo 1 — garantir que estamos em 'you/selling' com página carregada
        # ════════════════════════════════════════════════════════════════════
        URL_LISTA = 'https://www.facebook.com/marketplace/you/selling'
        # Sempre recarrega para garantir estado limpo e cards visíveis
        self.log("   🔗 Carregando lista de classificados...")
        try:
            page.goto(URL_LISTA, timeout=60000)
            # Aguarda os cards carregarem — espera pelo menos um link de item
            try:
                page.wait_for_selector(
                    'a[href*="/marketplace/item/"]',
                    timeout=15000
                )
            except Exception:
                pass  # pode não ter links com /item/ se fb_id não salvo
            time.sleep(3)
            self._check_bloqueio(page)
        except Exception as e:
            self.log(f"   ❌ Erro ao acessar lista: {str(e)[:80]}")
            return False

        # ════════════════════════════════════════════════════════════════════
        # Passo 2 — localizar e clicar no "..." usando JS para subir no DOM
        # ════════════════════════════════════════════════════════════════════
        btn_tres_pontos = None
        MAX_SCROLLS = 8

        for scroll_n in range(MAX_SCROLLS):
            # ── Estratégia A: pelo fb_id no href do link ─────────────────────
            if fb_id_esperado and btn_tres_pontos is None:
                try:
                    link_loc = page.locator(
                        f'a[href*="/marketplace/item/{fb_id_esperado}"]'
                    ).first
                    if link_loc.is_visible(timeout=2000):
                        self.log(f"   ✅ Link do anúncio localizado pelo ID.")
                        btn_tres_pontos = _encontrar_btn_tres_pontos_js(link_loc)
                except Exception as e:
                    self.log(f"   ⚠️ Estratégia ID: {str(e)[:60]}")

            # ── Estratégia B: pelo texto do título ───────────────────────────
            if btn_tres_pontos is None and titulo_esperado:
                try:
                    # Pega todos os elementos com esse texto e testa cada um
                    titulo_locs = page.get_by_text(
                        titulo_esperado.strip(), exact=False
                    ).all()
                    self.log(f"   🔍 Título encontrado em {len(titulo_locs)} elemento(s).")
                    for loc in titulo_locs[:5]:
                        try:
                            if not loc.is_visible(timeout=500):
                                continue
                            btn = _encontrar_btn_tres_pontos_js(loc)
                            if btn:
                                btn_tres_pontos = btn
                                self.log("   ✅ Botão '...' localizado pelo título.")
                                break
                        except Exception:
                            continue
                except Exception as e:
                    self.log(f"   ⚠️ Estratégia título: {str(e)[:60]}")

            if btn_tres_pontos:
                break

            # Ainda não achou — rola para carregar mais cards
            self.log(f"   ↕️ Rolando para carregar mais cards... ({scroll_n + 1}/{MAX_SCROLLS})")
            altura_antes = page.evaluate("document.body.scrollHeight")
            page.mouse.wheel(0, 2500)
            time.sleep(2)
            altura_depois = page.evaluate("document.body.scrollHeight")
            if altura_depois == altura_antes:
                self.log("   ↕️ Fim da lista atingido.")
                break

        if btn_tres_pontos is None:
            self.log("   ❌ Botão '...' não encontrado na lista.")
            self.log("      O anúncio pode não estar mais ativo, ou o título/ID diverge.")
            return False

        # ════════════════════════════════════════════════════════════════════
        # Passo 3 — scroll até o botão e executar exclusão
        # ════════════════════════════════════════════════════════════════════
        self.log("   🔘 Clicando no botão '...'...")
        try:
            btn_tres_pontos.scroll_into_view_if_needed()
            time.sleep(0.6)
        except Exception:
            pass

        return _executar_exclusao(btn_tres_pontos)


    # ════════════════════════════════════════════════════════════════════
    def iniciar_renovacao_unico(self, postagem_id):
        # CORREÇÃO: faltava a checagem de self.running (mesmo bug de
        # confirmar_remover) — sem ela, dava para rodar uma renovação ao
        # mesmo tempo que outra operação já estava em andamento.
        if self.running:
            ui_aviso(self, "Aguarde", "Já existe uma operação em andamento.", tipo="aviso")
            return
        self._capturar_config_automacao()
        threading.Thread(target=self._run_renovar, args=([postagem_id],), daemon=True).start()

    def iniciar_renovacao_todos(self):
        if self.running:
            ui_aviso(self, "Aguarde", "Já existe uma operação em andamento.", tipo="aviso")
            return
        elegíveis = db_get_postagens_para_renovar()
        if not elegíveis:
            ui_aviso(self, "Renovação", "Nenhum anúncio elegível para renovação no momento.\n"
                     "(É necessário pelo menos 7 dias desde a última renovação/postagem)", tipo="info")
            return
        ids = [p['id'] for p in elegíveis]
        self.log(f"⏫ {len(ids)} anúncio(s) elegível(is) para renovação.")
        self._capturar_config_automacao()
        threading.Thread(target=self._run_renovar, args=(ids,), daemon=True).start()

    def _run_renovar(self, postagem_ids):
        """Wrapper: garante liberação do lock do navegador e o reset do
        estado da UI mesmo em retornos antecipados/erros.

        CORREÇÃO: mesmo bug do _run_remover/_run_verificar_anuncios —
        _reset_botoes() era chamado só no final do corpo, depois do 'with
        sync_playwright()'; um 'return' antecipado (sem login) pulava essa
        chamada e travava self.running=True para sempre."""
        self._browser_lock.acquire()
        try:
            self._run_renovar_corpo(postagem_ids)
        finally:
            self._browser_lock.release()
            self._reset_botoes()

    def _run_renovar_corpo(self, postagem_ids):
        self.running = True
        self.after(0, lambda: self.btn_start.configure(state="disabled"))
        browser = None
        with PLAYWRIGHT_LOCK, sync_playwright() as p:
            try:
                browser, page = self._abrir_browser_logado(p)
                if page is None:
                    self.log("⚠️ Renovação interrompida — sem login.")
                    return

                for postagem_id in postagem_ids:
                    if not self.running: break
                    with db_conn() as conn:
                        row = conn.execute(
                            "SELECT po.*, pr.titulo FROM postagens po "
                            "JOIN produtos pr ON po.produto_id=pr.id "
                            "WHERE po.id=?", (postagem_id,)
                        ).fetchone()
                    post = dict(row) if row else None
                    if not post: continue

                    self.log(f"\n⏫ Renovando: {post.get('titulo', f'#{postagem_id}')}")

                    url_alvo = post.get('url_anuncio', '')
                    fb_id    = post.get('fb_listing_id', '')
                    if not url_alvo and fb_id:
                        url_alvo = f"https://www.facebook.com/marketplace/item/{fb_id}/"

                    if url_alvo:
                        page.goto(url_alvo, timeout=60000)
                    else:
                        page.goto('https://www.facebook.com/marketplace/you/selling', timeout=60000)

                    time.sleep(4)
                    self._check_bloqueio(page)

                    renovado = self._tentar_renovar_anuncio(page)

                    if renovado:
                        db_marcar_renovado(postagem_id)
                        self.log(f"✅ Anúncio renovado — voltou ao topo!")
                        self.after(0, self.renderizar_lista_anuncios)
                    else:
                        self.log(f"⚠️ Não foi possível renovar automaticamente. "
                                  f"Tente manualmente: {url_alvo}")

                    if len(postagem_ids) > 1:
                        time.sleep(random.randint(10, 25))

            except Exception as e:
                self.log_erro("Erro na renovação do anúncio", e)
            finally:
                if browser:
                    try: browser.close()
                    except Exception: pass
        # (self._reset_botoes() agora é chamado pelo wrapper _run_renovar,
        # que garante execução mesmo em retornos antecipados — ver acima)

    def _tentar_renovar_anuncio(self, page):
        """Tenta clicar no botão de renovar/reanunciar do Facebook Marketplace."""
        renovar = self._find_first_visible(page, [
            {"kind": "role", "role": "button", "value": "Renovar"},
            {"kind": "role", "role": "button", "value": "Reanunciar"},
            {"kind": "role", "role": "button", "value": "Renew"},
            {"kind": "role", "role": "button", "value": "Relist"},
            {"kind": "text", "value": "Renovar anúncio"},
            {"kind": "text", "value": "Renew listing"},
            {"kind": "css",  "value": '[aria-label*="enovar" i]'},
            {"kind": "css",  "value": '[aria-label*="enew" i]'},
        ], timeout_ms=5000)

        if not renovar:
            # Tenta via menu de opções
            menu = self._find_first_visible(page, [
                {"kind": "css",  "value": '[aria-label="Mais opções"]'},
                {"kind": "css",  "value": '[aria-label="More options"]'},
                {"kind": "css",  "value": '[aria-haspopup="menu"]'},
            ], timeout_ms=3000)
            if menu:
                self.human_click(page, menu)
                time.sleep(1.2)
                renovar = self._find_first_visible(page, [
                    {"kind": "text", "value": "Renovar"},
                    {"kind": "text", "value": "Reanunciar"},
                    {"kind": "text", "value": "Renew"},
                    {"kind": "text", "value": "Relist"},
                    {"kind": "role", "role": "menuitem", "value": "Renovar"},
                    {"kind": "role", "role": "menuitem", "value": "Renew"},
                ], timeout_ms=3000)

        if not renovar:
            return False

        self.human_click(page, renovar)
        time.sleep(3)

        # Confirmar se aparecer botão de confirmação
        confirmar = self._find_first_visible(page, [
            {"kind": "role", "role": "button", "value": "Renovar"},
            {"kind": "role", "role": "button", "value": "Confirmar"},
            {"kind": "role", "role": "button", "value": "Renew"},
            {"kind": "role", "role": "button", "value": "Confirm"},
        ], timeout_ms=3000)
        if confirmar:
            self.human_click(page, confirmar)
            time.sleep(3)

        return True

    # ════════════════════════════════════════════════════════════════════
    # 5. COLETA DE MÉTRICAS
    # ════════════════════════════════════════════════════════════════════
    def _iniciar_coleta_metricas_background(self):
        """Inicia a thread de coleta automática periódica."""
        self._metrics_stop.clear()
        self._metrics_thread = threading.Thread(
            target=self._loop_metricas_background, daemon=True)
        self._metrics_thread.start()

    def _loop_metricas_background(self):
        """Aguarda o intervalo configurado, então dispara a coleta."""
        while not self._metrics_stop.is_set():
            # CORREÇÃO: lê o atributo simples (atualizado via trace na
            # thread principal) em vez de self.var_intervalo_metricas.get()
            # direto — evita acessar o Tkinter fora da thread principal.
            horas = self._live_intervalo_metricas_h or 24
            segundos = horas * 3600
            # Espera em fatias de 60s para ser interrompível
            for _ in range(segundos // 60):
                if self._metrics_stop.is_set():
                    return
                time.sleep(60)
            if not self._metrics_stop.is_set():
                self.log(f"📊 Iniciando coleta automática de métricas ({horas}h)...")
                self._coletar_metricas_todas()

    def iniciar_coleta_metricas_manual(self):
        self._capturar_config_automacao()
        threading.Thread(target=self._coletar_metricas_todas, daemon=True).start()

    def _coletar_metricas_todas(self):
        """Wrapper: garante liberação do lock do navegador."""
        self._browser_lock.acquire()
        try:
            self._coletar_metricas_todas_corpo()
        finally:
            self._browser_lock.release()

    def _coletar_metricas_todas_corpo(self):
        """Percorre cada anúncio ativo e coleta métricas de desempenho.

        Antes desta correção, o código simplesmente navegava até a URL
        salva e tentava ler números da página — se o anúncio tivesse sido
        excluído manualmente pelo Facebook (algo que o usuário faz fora do
        app o tempo todo), a página de "conteúdo não encontrado" não tem
        nenhum número pra ler, e o código gravava 0/0/0 no histórico como
        se fosse desempenho real, sem NUNCA corrigir o status do anúncio
        pra 'Removido'. Na prática o anúncio ficava pra sempre marcado como
        Ativo, sendo "medido" pra sempre, e o histórico de métricas ficava
        poluído com zeros que não significam nada.

        Agora, antes de tentar ler métricas, cada anúncio passa pelo mesmo
        detector de exclusão usado na aba de Verificação de Anúncios
        (_verificar_anuncio_no_facebook). Se for confirmado removido, o
        status é corrigido na hora e a coleta de métricas é pulada pra
        aquele anúncio — sem travar o restante da coleta.
        """
        postagens = db_get_postagens_ativas()
        if not postagens:
            self.log("📊 Nenhum anúncio ativo para coletar métricas.")
            return

        self.log(f"📊 Coletando métricas de {len(postagens)} anúncio(s)...")
        browser = None
        coletadas       = 0
        removidos       = 0
        sem_dados       = 0
        sem_referencia  = 0
        with PLAYWRIGHT_LOCK, sync_playwright() as p:
            try:
                browser, page = self._abrir_browser_logado(p)
                if page is None:
                    self.log("⚠️ Coleta interrompida — sem login.")
                    return

                for post in postagens:
                    titulo = post.get('titulo') or f"#{post['id']}"
                    try:
                        url_alvo = post.get('url_anuncio', '')
                        fb_id    = post.get('fb_listing_id', '')
                        if not url_alvo and fb_id:
                            url_alvo = f"https://www.facebook.com/marketplace/item/{fb_id}/"
                        if not url_alvo:
                            sem_referencia += 1
                            self.log(f"   ⏭️ '{titulo[:35]}' sem URL/ID salvo — "
                                     f"não dá pra medir, pulando.")
                            continue

                        # ── 1. Confirma se o anúncio ainda existe ─────────
                        # (a mesma chamada já deixa a página carregada na
                        # URL do anúncio — não precisa navegar de novo)
                        existe, motivo = self._verificar_anuncio_no_facebook(page, url_alvo, titulo)

                        if existe is False:
                            db_marcar_removido(post['id'])
                            removidos += 1
                            self.log(f"   🗑 '{titulo[:35]}' foi excluído do Facebook "
                                     f"({motivo}) — status corrigido, sem coletar métrica.")
                            time.sleep(random.randint(3, 6))
                            continue

                        if existe is None:
                            # Inconclusivo: não sabemos se ainda existe, mas a página
                            # já carregou — tenta ler métricas mesmo assim, com cautela.
                            self.log(f"   ⚠️ '{titulo[:35]}' — {motivo}; "
                                     f"tentando ler métricas mesmo assim.")

                        # ── 2. Extrai métricas da página já carregada ─────
                        cliques, views, msgs, encontrou = self._extrair_metricas(page)

                        if not encontrou:
                            sem_dados += 1
                            self.log(f"   ⚠️ '{titulo[:35]}' — não encontrei nenhum "
                                     f"número de desempenho nessa página; mantendo o "
                                     f"histórico anterior em vez de gravar zeros.")
                            time.sleep(random.randint(5, 12))
                            continue

                        db_salvar_metrica(post['id'], cliques, views, msgs)
                        coletadas += 1
                        self.log(f"📊 {titulo[:30]}: 👆{cliques} cliques / 👁{views} views / 💬{msgs} msgs")

                        time.sleep(random.randint(5, 12))

                    except Exception as e:
                        self.log(f"⚠️ Erro ao coletar métricas do anúncio #{post['id']}: {str(e)[:80]}")

            except Exception as e:
                self.log_erro("Erro na coleta de métricas", e)
            finally:
                if browser:
                    try: browser.close()
                    except Exception: pass

        resumo = (f"✅ Coleta concluída — 📊 {coletadas} medido(s)  "
                  f"🗑 {removidos} exclusão(ões) detectada(s)")
        if sem_dados:
            resumo += f"  ⚠️ {sem_dados} sem dados legíveis"
        if sem_referencia:
            resumo += f"  ⏭️ {sem_referencia} sem URL/ID"
        self.log(resumo)

        if removidos:
            self.after(0, self.renderizar_lista_anuncios)
            self.after(0, self.renderizar_lista_produtos)
        self.after(0, self.renderizar_metricas)

    def _extrair_metricas(self, page):
        """Extrai métricas da página do anúncio no Facebook Marketplace.

        Retorna (cliques, views, mensagens, encontrou_dados). `encontrou_dados`
        distingue "confirmei que é zero" de "não consegui ler nada" — antes a
        função devolvia sempre 0 nos três campos quando nada batia, e quem
        chamava não tinha como diferenciar desempenho realmente zerado de uma
        falha de leitura (ex.: página de anúncio excluído, layout mudou,
        seção de insights não carregou). Isso permite ao chamador decidir não
        gravar métrica nenhuma em vez de poluir o histórico com zeros falsos.
        """
        import re
        cliques = 0
        views   = 0
        msgs    = 0
        achou_views   = False
        achou_cliques = False
        achou_msgs    = False

        texto_pagina = ""
        try:
            texto_pagina = page.inner_text("body")
        except Exception:
            pass

        # Padrões PT/EN para visualizações
        padroes_views = [
            r'(\d[\d.,]*)\s*(?:pessoa[s]?\s+visualiz|view[s]?\s+in\s+the\s+past|pessoas\s+viram)',
            r'(\d[\d.,]*)\s*visualiza[çc][ão][oe][es]?',
            r'(\d[\d.,]*)\s*view[s]?',
        ]
        for pat in padroes_views:
            m = re.search(pat, texto_pagina, re.IGNORECASE)
            if m:
                try:
                    views = int(m.group(1).replace('.', '').replace(',', ''))
                    achou_views = True
                    break
                except Exception:
                    pass

        # Padrões para cliques / interesse
        padroes_cliques = [
            r'(\d[\d.,]*)\s*(?:clique[s]?|click[s]?)',
            r'(\d[\d.,]*)\s*pessoa[s]?\s+(?:clicou|clicaram|interessad)',
            r'(\d[\d.,]*)\s*people\s+(?:clicked|interested)',
        ]
        for pat in padroes_cliques:
            m = re.search(pat, texto_pagina, re.IGNORECASE)
            if m:
                try:
                    cliques = int(m.group(1).replace('.', '').replace(',', ''))
                    achou_cliques = True
                    break
                except Exception:
                    pass

        # Padrões para mensagens
        padroes_msgs = [
            r'(\d[\d.,]*)\s*mensagen[s]?',
            r'(\d[\d.,]*)\s*message[s]?',
        ]
        for pat in padroes_msgs:
            m = re.search(pat, texto_pagina, re.IGNORECASE)
            if m:
                try:
                    msgs = int(m.group(1).replace('.', '').replace(',', ''))
                    achou_msgs = True
                    break
                except Exception:
                    pass

        # Se não encontrou nada por regex, tenta elementos específicos de insights
        if not achou_views and not achou_cliques:
            try:
                insights = page.locator('[data-testid*="insight"], [class*="insight"]').all()
                for el in insights:
                    txt = el.inner_text()
                    nums = re.findall(r'\d+', txt)
                    if nums and not achou_views:
                        views = int(nums[0])
                        achou_views = True
            except Exception:
                pass

        encontrou_dados = achou_views or achou_cliques or achou_msgs
        return cliques, views, msgs, encontrou_dados

    # ════════════════════════════════════════════════════════════════════
    # DESTRUIÇÃO LIMPA
    # ════════════════════════════════════════════════════════════════════
    def on_closing(self):
        self._metrics_stop.set()
        self.destroy()


if __name__ == "__main__":
    app = App()
    app.protocol("WM_DELETE_WINDOW", app.on_closing)
    app.mainloop()