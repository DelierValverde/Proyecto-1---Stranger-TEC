# StrangerTEC Morse Translator — Interfaz Grafica 
# Proyecto 1 | Python 3  |  Fundamentos de la programación  |  I Semestre 2026

import tkinter as tk
import random
import threading
import time
import queue
import socket

# ── Constantes de la aplicacion ───────────────────────────────────
APP_TITLE  = "StrangerTEC Morse Translator"

# ── Paleta de colores (tema Stranger Things) ──────────────────────
BG_BLACK   = "#0a0a0f"
BG_DARK    = "#12121a"
BG_PANEL   = "#1a1a26"
RED_NEON   = "#ff2a2a"
RED_GLOW   = "#cc0000"
AMBER      = "#ffb300"
GREEN_ON   = "#00ff44"
WHITE_DIM  = "#888899"
WHITE_FULL = "#e8e8f0"
RED_ERR    = "#ff4444"

# ── Fuentes ───────────────────────────────────────────────────────
FONT_MONO  = ("Courier New", 13, "bold")
FONT_SMALL = ("Courier New", 10)
FONT_BIG   = ("Courier New", 16, "bold")

# ── Tabla Morse ───────────────────────────────────────────────────
MORSE_MAP = {
    'A': '.-',    'B': '-...',  'C': '-.-.',  'D': '-..',
    'E': '.',     'F': '..-.',  'G': '--.',   'H': '....',
    'I': '..',    'J': '.---',  'K': '-.-',   'L': '.-..',
    'M': '--',    'N': '-.',    'O': '---',   'P': '.--.',
    'Q': '--.-',  'R': '.-.',   'S': '...',   'T': '-',
    'U': '..-',   'V': '...-',  'W': '.--',   'X': '-..-',
    'Y': '-.--',  'Z': '--..',
    '0': '-----', '1': '.----', '2': '..---', '3': '...--',
    '4': '....-', '5': '.....', '6': '-....', '7': '--...',
    '8': '---..',  '9': '----.',
    '+': '.-.-.',  '-': '-....-',
}

MORSE_DECODE = {v: k for k, v in MORSE_MAP.items()}

def texto_a_morse(texto):
    """Convierte texto a su representacion en Morse."""
    resultado = []
    for char in texto.upper():
        if char == ' ':
            resultado.append('/')
        else:
            resultado.append(MORSE_MAP.get(char, '?'))
    return ' '.join(resultado)

# ── Frases predeterminadas (max 16 caracteres) ────────────────────
DEFAULT_PHRASES = [
    "SOS", "SI", "NO", "AYUDA", "PELIGRO",
    "A+B", "A-B", "5+5", "5-5", "O K",
]

# ── Temporización Morse (barra espaciadora, Jugador A) ────────────
DOT_MAX_MS  = 400    # Presiones <= 400 ms = punto (.)
GAP_CHAR_MS = 600    # Silencio de 600 ms -> decodifica el caracter
GAP_WORD_MS = 1400   # Silencio de 1400 ms -> espacio entre palabras
GAP_DONE_MS = 3000   # Silencio de 3000 ms -> fin del mensaje

# ── Configuracion de filas ──────────────────────────────────────────
PICO_HOST = ""
PICO_PORT = 5000

LED_ROWS = [
    ("Fila 1  LED14", ['A','C','E','G','I','K','M','P','R','T','V','X','Z']),
    ("Fila 2  LED15", ['B','D','F','H','J','L','N','O','Q','S','U','W','Y']),
    ("Fila 3  LED16", ['0','1','2','3','4','5','6','7','8','9','-','+']),
]


# ================================================================
#  WiFi
# ================================================================

class WiFiManager:
    """
    Cliente TCP que se conecta al servidor de la Pico W.
    El hilo de lectura deposita cada linea en la cola q_in.
    """

    def __init__(self, q_in):
        self.q_in    = q_in
        self._sock   = None
        self.active  = False
        self._thread = None
        self._buf    = b""

    def connect(self, host, port=PICO_PORT):
        """Abre la conexion TCP y arranca el hilo lector."""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(5)
            s.connect((host, port))
            s.settimeout(None)
            self._sock  = s
            self.active = True
            self._buf   = b""
            self._thread = threading.Thread(target=self._read_loop, daemon=True)
            self._thread.start()
            return True
        except Exception as e:
            print(f"[WiFi] Error al conectar: {e}")
            return False

    def disconnect(self):
        """Cierra la conexion TCP activa."""
        self.active = False
        if self._sock:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None

    def send(self, msg):
        """Envia un comando de texto a la Pico W."""
        if self._sock:
            try:
                self._sock.sendall((msg + '\n').encode())
            except Exception as e:
                print(f"[WiFi] Error al enviar: {e}")
                self._sock = None

    def _read_loop(self):
        """Hilo de lectura: deposita cada linea recibida en la cola."""
        while self.active:
            try:
                chunk = self._sock.recv(256)
                if not chunk:
                    break
                self._buf += chunk
                while b'\n' in self._buf:
                    line, _, self._buf = self._buf.partition(b'\n')
                    text = line.decode(errors='ignore').strip()
                    if text:
                        self.q_in.put(text)
            except Exception:
                pass
            time.sleep(0.005)


# ================================================================
#  Estado del juego
# ================================================================

class GameState:
    def __init__(self):
        self.phrases         = list(DEFAULT_PHRASES)
        self.current_phrase  = ""
        self.unit_ms         = 200
        self.game_mode       = "simple"
        self.round           = 1
        self.score_a         = 0
        self.score_b         = 0
        self.current_turn    = 'A'
        self.input_text_a    = ""
        self.morse_text_a    = ""
        self.decoded_msg_a   = ""
        self.decoded_msg_b   = ""
        self.turn_start_time = 0.0
        self.pico_host       = ""

    def select_random_phrase(self):
        self.current_phrase = random.choice(self.phrases).upper()
        return self.current_phrase

    def calculate_score(self, original, attempt, elapsed_s, valid_word=True):
        """
        Puntaje base: % de caracteres correctos en la misma posicion.
        Bonus por velocidad (solo si la palabra es valida):
          < 30 s -> +30  |  < 60 s -> +15  |  >= 60 s -> +0
        Maximo: 130 puntos.
        """
        orig    = original.upper().replace(' ', '')
        att     = attempt.upper().replace(' ', '')
        total   = len(orig)
        if total == 0:
            return 0
        correct = sum(1 for a, b in zip(orig, att) if a == b)
        base    = int((correct / total) * 100)
        if valid_word:
            bonus = 30 if elapsed_s < 30 else (15 if elapsed_s < 60 else 0)
        else:
            bonus = 0
        return min(base + bonus, 130)

    def reset_round(self):
        self.input_text_a    = ""
        self.morse_text_a    = ""
        self.decoded_msg_a   = ""
        self.decoded_msg_b   = ""
        self.current_turn    = 'A'
        self.turn_start_time = time.time()


# ================================================================
#  Ventana principal
# ================================================================

class StrangerTECApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1100x750")
        self.minsize(900, 650)
        self.configure(bg=BG_BLACK)
        self.resizable(True, True)

        self.state_obj  = GameState()
        self.serial_q   = queue.Queue()
        self.serial_mgr = WiFiManager(self.serial_q)

        self._frames = {}
        container = tk.Frame(self, bg=BG_BLACK)
        container.pack(fill="both", expand=True)
        container.grid_rowconfigure(0, weight=1)
        container.grid_columnconfigure(0, weight=1)

        for ScreenClass in (ScreenMain, ScreenConfig, ScreenGame, ScreenResult):
            name  = ScreenClass.__name__
            frame = ScreenClass(parent=container, controller=self)
            self._frames[name] = frame
            frame.grid(row=0, column=0, sticky="nsew")

        self.show_frame("ScreenMain")
        self._poll_serial()

    def show_frame(self, name):
        frame = self._frames[name]
        frame.tkraise()
        if hasattr(frame, 'on_show'):
            frame.on_show()

    def _poll_serial(self):
        """Revisa la cola de mensajes TCP cada 50 ms y los procesa."""
        try:
            while not self.serial_q.empty():
                self._handle_serial(self.serial_q.get_nowait())
        except Exception:
            pass
        self.after(50, self._poll_serial)

    def _handle_serial(self, line):
        """Interpreta un mensaje recibido de la Pico W y actualiza la UI."""
        game_frame = self._frames.get("ScreenGame")

        if line == "READY":                          
            pass  # conexión confirmada

        elif line == "PHRASE_DONE":                  
            if game_frame:
                game_frame._update_status()

        elif line == "BUZZER_DONE":                  
            if game_frame:
                game_frame._update_status()

        elif line.startswith("CHAR:"):
            self.state_obj.decoded_msg_b += line[5:]
            if game_frame:
                game_frame.update_player_b_display()

        elif line == "WORD_SEP":
            self.state_obj.decoded_msg_b += ' '
            if game_frame:
                game_frame.update_player_b_display()

        elif line.startswith("MORSE:"):
            if game_frame:
                game_frame.update_morse_hint(line[6:], 'B')

        elif line == "INPUT_DONE":
            if game_frame:
                game_frame.on_input_done_b()
        
        elif line.startswith("UNIT_OK"):
            game_frame = self._frames.get("ScreenGame")
            st = self.controller.state_obj
            phrase = st.current_phrase
            if st.game_mode == 'simple':
                self.serial_mgr.send(f"PHRASE:{phrase}")
            else:
                self.serial_mgr.send(f"BUZZER:{phrase}")


# ================================================================
#  Menu de inicio
# ================================================================

class ScreenMain(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, bg=BG_BLACK)
        self.controller = controller
        self._build()

    def _build(self):
        title_frame = tk.Frame(self, bg=BG_BLACK)
        title_frame.pack(pady=(50, 5))
        tk.Label(title_frame, text="STRANGER",
                 font=("Georgia", 48, "bold"), fg=RED_NEON, bg=BG_BLACK).pack()
        tk.Label(title_frame, text="TEC",
                 font=("Georgia", 36, "bold"), fg=RED_NEON, bg=BG_BLACK).pack()
        tk.Label(self, text="— MORSE TRANSLATOR —",
                 font=("Courier New", 14), fg=WHITE_DIM, bg=BG_BLACK).pack()

        tk.Frame(self, height=2, bg=RED_GLOW, width=400).pack(pady=18)

        btn_cfg = dict(font=FONT_BIG, bd=0, relief="flat", cursor="hand2", width=22, pady=12)
        tk.Button(self, text="▶  NUEVA PARTIDA",
                  bg=RED_GLOW, fg=WHITE_FULL, activebackground=RED_NEON,
                  command=lambda: self.controller.show_frame("ScreenConfig"),
                  **btn_cfg).pack(pady=8)
        tk.Button(self, text="⚙  CONFIGURACION",
                  bg=BG_PANEL, fg=AMBER, activebackground=BG_DARK,
                  command=lambda: self.controller.show_frame("ScreenConfig"),
                  **btn_cfg).pack(pady=8)

        self.lbl_conn = tk.Label(self, text="● Sin conexion WiFi (modo simulacion)",
                                 font=FONT_SMALL, fg=WHITE_DIM, bg=BG_BLACK)
        self.lbl_conn.pack(pady=(30, 4))

        ip_frame = tk.Frame(self, bg=BG_BLACK)
        ip_frame.pack()
        tk.Label(ip_frame, text="IP de la Pico W:",
                 font=FONT_SMALL, fg=AMBER, bg=BG_BLACK).pack(side="left", padx=(0, 6))
        self.entry_ip = tk.Entry(ip_frame, font=FONT_SMALL, bg=BG_DARK, fg=WHITE_FULL,
                                 insertbackground=AMBER, relief="flat", bd=4, width=18)
        self.entry_ip.insert(0, "172.20.193.115")
        self.entry_ip.pack(side="left")
        tk.Button(ip_frame, text="Conectar", font=FONT_SMALL, bg=BG_PANEL, fg=AMBER,
                  bd=0, cursor="hand2", command=self._connect_wifi).pack(side="left", padx=6)

        tk.Label(self, text="Sin conexion.",
                 font=("Courier New", 9), fg=WHITE_DIM, bg=BG_BLACK).pack(pady=12)

    def _connect_wifi(self):
        global PICO_HOST
        host = self.entry_ip.get().strip()
        if not host:
            self.lbl_conn.config(text="● Ingresa la IP de la Pico W", fg=RED_ERR)
            return
        self.lbl_conn.config(text=f"● Conectando a {host}:{PICO_PORT}…", fg=AMBER)
        self.update()
        self.controller.serial_mgr.disconnect()
        ok = self.controller.serial_mgr.connect(host, PICO_PORT)
        if ok:
            PICO_HOST = host
            self.controller.state_obj.pico_host = host
            self.lbl_conn.config(text=f"● Conectado: {host}:{PICO_PORT}", fg=GREEN_ON)
        else:
            self.lbl_conn.config(text=f"● Error al conectar con {host}", fg=RED_ERR)


# ================================================================
#  Configuracion del juego
# ================================================================

class ScreenConfig(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, bg=BG_BLACK)
        self.controller = controller
        self._build()

    def _build(self):
        hdr = tk.Frame(self, bg=BG_BLACK)
        hdr.pack(fill="x", pady=(20, 10), padx=30)
        tk.Label(hdr, text="CONFIGURACION",
                 font=("Georgia", 22, "bold"), fg=RED_NEON, bg=BG_BLACK).pack(side="left")
        tk.Button(hdr, text="← Volver", font=FONT_SMALL, bg=BG_PANEL, fg=WHITE_DIM,
                  bd=0, cursor="hand2",
                  command=lambda: self.controller.show_frame("ScreenMain")).pack(side="right")

        btn_frame = tk.Frame(self, bg=BG_BLACK)
        btn_frame.pack(pady=(8, 4))
        tk.Button(btn_frame, text="▶  INICIAR PARTIDA",
                  font=("Courier New", 18, "bold"), bg=RED_GLOW, fg=WHITE_FULL,
                  activebackground=RED_NEON, bd=0, cursor="hand2", pady=14, padx=30,
                  command=self._start_game).pack()

        cols = tk.Frame(self, bg=BG_BLACK)
        cols.pack(fill="both", expand=True, padx=30, pady=8)

        # Columna izquierda: lista de frases
        left = tk.LabelFrame(cols, text=" Lista de Frases (max 16 caracteres) ",
                             font=FONT_SMALL, fg=AMBER, bg=BG_PANEL, bd=1, relief="solid")
        left.pack(side="left", fill="both", expand=True, padx=(0, 15))
        self.phrase_vars = []
        for i, phrase in enumerate(DEFAULT_PHRASES):
            row = tk.Frame(left, bg=BG_PANEL)
            row.pack(fill="x", padx=10, pady=3)
            tk.Label(row, text=f"{i+1:02d}.", font=FONT_SMALL, fg=WHITE_DIM,
                     bg=BG_PANEL, width=3).pack(side="left")
            var = tk.StringVar(value=phrase)
            tk.Entry(row, textvariable=var, font=FONT_SMALL, bg=BG_DARK, fg=WHITE_FULL,
                     insertbackground=AMBER, relief="flat", bd=4, width=18).pack(side="left", padx=4)
            self.phrase_vars.append(var)

        # Columna derecha: opciones de velocidad, modo y referencia Morse
        right = tk.Frame(cols, bg=BG_BLACK)
        right.pack(side="right", fill="y")

        spd = tk.LabelFrame(right, text=" Velocidad (Unidad Morse) ",
                            font=FONT_SMALL, fg=AMBER, bg=BG_PANEL, bd=1, relief="solid")
        spd.pack(fill="x", pady=(0, 15))
        self.unit_var = tk.StringVar(value="A")
        for label, val in [("A — 0.2 s (Rapido)", "A"), ("B — 0.3 s (Normal)", "B")]:
            tk.Radiobutton(spd, text=label, variable=self.unit_var, value=val,
                           font=FONT_SMALL, fg=WHITE_FULL, bg=BG_PANEL,
                           selectcolor=RED_GLOW, activebackground=BG_PANEL,
                           command=self._on_unit_change).pack(anchor="w", padx=10, pady=5)

        mode_frame = tk.LabelFrame(right, text=" Modo de Transmision ",
                                   font=FONT_SMALL, fg=AMBER, bg=BG_PANEL, bd=1, relief="solid")
        mode_frame.pack(fill="x", pady=(0, 15))
        self.game_mode_var = tk.StringVar(value="simple")
        for label, val in [("Transmision Simple", "simple"),
                           ("Escucha y Transmision", "listen")]:
            tk.Radiobutton(mode_frame, text=label, variable=self.game_mode_var, value=val,
                           font=FONT_SMALL, fg=WHITE_FULL, bg=BG_PANEL,
                           selectcolor=RED_GLOW, activebackground=BG_PANEL
                           ).pack(anchor="w", padx=10, pady=5)

        ref = tk.LabelFrame(right, text=" Referencia Morse ",
                            font=FONT_SMALL, fg=AMBER, bg=BG_PANEL, bd=1, relief="solid")
        ref.pack(fill="both", expand=True)
        self._build_morse_ref(ref)

    def _build_morse_ref(self, parent):
        """Cuadricula de referencia Morse (A-Z, 0-9, +, -)."""
        chars = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+-")
        grid  = tk.Frame(parent, bg=BG_PANEL)
        grid.pack(padx=6, pady=6)
        cols_per_row = 6
        for i, ch in enumerate(chars):
            cell = tk.Frame(grid, bg=BG_DARK, bd=1, relief="solid")
            cell.grid(row=i // cols_per_row, column=i % cols_per_row, padx=2, pady=2, sticky="nsew")
            tk.Label(cell, text=ch, font=("Courier New", 9, "bold"),
                     fg=AMBER, bg=BG_DARK, width=2).pack()
            tk.Label(cell, text=MORSE_MAP.get(ch, ''), font=("Courier New", 8),
                     fg=WHITE_DIM, bg=BG_DARK, width=7).pack()

    def _on_unit_change(self):
        val = self.unit_var.get()
        self.controller.state_obj.unit_ms = 200 if val == 'A' else 300
        self.controller.serial_mgr.send(f"UNIT:{val}")

    def _start_game(self):
        st = self.controller.state_obj
        frases = [v.get().upper()[:16].strip() for v in self.phrase_vars if v.get().strip()]
        st.phrases   = frases if frases else list(DEFAULT_PHRASES)
        st.game_mode = self.game_mode_var.get()
        st.unit_ms   = 200 if self.unit_var.get() == 'A' else 300
        st.score_a   = 0
        st.score_b   = 0
        st.round     = 1
        self.controller.serial_mgr.send(f"UNIT:{self.unit_var.get()}")
        self.controller.show_frame("ScreenGame")


# ================================================================
#  Pantalla principal del juego
# ================================================================

class ScreenGame(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, bg=BG_BLACK)
        self.controller      = controller
        self._space_down_at  = None   # Timestamp del inicio de la presion del ESPACIO
        self._last_release   = None   # Timestamp del ultimo soltado
        self._current_syms   = ""     # Simbolos (. -) del caracter en curso
        self._morse_input    = ""     # Secuencia Morse completa del turno de A
        self._space_timer_id = None   # ID del temporizador de gap activo
        self._input_active   = False  # True mientras A puede ingresar datos
        self._build()

    def on_show(self):
        """Inicializa una nueva ronda al mostrar esta pantalla."""
        st = self.controller.state_obj
        st.reset_round()
        phrase = st.select_random_phrase()

        self._update_round_label()
        self._update_score_display()
        self._clear_inputs()
        self._reset_space_state()

        if st.game_mode == 'simple':
            self._set_phrase_display(phrase)
            self.controller.serial_mgr.send(f"PHRASE:{phrase}")
            self._update_status(
                "Turno JUGADOR A — Usa la barra espaciadora para ingresar Morse y presiona Confirmar")
        else:
            self._set_phrase_display("?" * len(phrase))
            self.controller.serial_mgr.send(f"BUZZER:{phrase}")
            self._update_status(
                "Turno JUGADOR A — Escucha el buzzer, ingresa en Morse con la barra espaciadora y confirma")

        st.current_turn    = 'A'
        st.turn_start_time = time.time()
        self.btn_send_a.config(state="normal")
        self._input_active = True
        self.space_area.config(state="normal")
        self.space_area.focus()

    def _build(self):
        """Construye todos los widgets de la pantalla de juego."""
        # Barra de encabezado
        hdr = tk.Frame(self, bg=BG_DARK, pady=8)
        hdr.pack(fill="x")
        tk.Label(hdr, text="STRANGER TEC",
                 font=("Georgia", 16, "bold"), fg=RED_NEON, bg=BG_DARK).pack(side="left", padx=20)
        self.lbl_round = tk.Label(hdr, text="Ronda 1", font=FONT_MONO, fg=AMBER, bg=BG_DARK)
        self.lbl_round.pack(side="left", padx=20)
        self.lbl_score = tk.Label(hdr, text="A: 0   B: 0", font=FONT_MONO, fg=GREEN_ON, bg=BG_DARK)
        self.lbl_score.pack(side="right", padx=20)
        tk.Button(hdr, text="Salir", font=FONT_SMALL, bg=BG_PANEL, fg=WHITE_DIM,
                  bd=0, cursor="hand2",
                  command=lambda: self.controller.show_frame("ScreenMain")
                  ).pack(side="right", padx=10)

        # Frase objetivo
        phrase_frame = tk.Frame(self, bg=BG_PANEL, pady=8)
        phrase_frame.pack(fill="x", padx=20, pady=(8, 0))
        tk.Label(phrase_frame, text="FRASE:", font=FONT_SMALL, fg=WHITE_DIM,
                 bg=BG_PANEL).pack(side="left", padx=(8, 4))
        self.lbl_phrase = tk.Label(phrase_frame, text="",
                                   font=("Georgia", 24, "bold"), fg=AMBER, bg=BG_PANEL)
        self.lbl_phrase.pack(side="left")

        # Panel LED virtual (replica la distribucion fisica del diagrama)
        self._led_labels = {}   # {char: (lbl_char, lbl_morse, cell)}
        led_frame = tk.LabelFrame(self, text=" Panel LED — Maqueta ",
                                  font=FONT_SMALL, fg=AMBER, bg=BG_PANEL, bd=1, relief="solid")
        led_frame.pack(fill="x", padx=20, pady=(8, 0))
        self._build_led_panel(led_frame)

        # Area central: paneles de jugadores
        center = tk.Frame(self, bg=BG_BLACK)
        center.pack(fill="both", expand=True, padx=20, pady=8)
        center.columnconfigure(0, weight=1)
        center.columnconfigure(1, weight=1)
        center.rowconfigure(0, weight=1)

        # Panel Jugador A
        panel_a = tk.LabelFrame(center, text=" JUGADOR A — Barra espaciadora ",
                                font=FONT_SMALL, fg=RED_NEON, bg=BG_PANEL, bd=1, relief="solid")
        panel_a.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        tk.Label(panel_a, text="Simbolos actuales:",
                 font=FONT_SMALL, fg=WHITE_DIM, bg=BG_PANEL).pack(anchor="w", padx=8, pady=(6, 0))
        self.lbl_syms_a = tk.Label(panel_a, text="", font=FONT_MONO, fg=AMBER, bg=BG_PANEL)
        self.lbl_syms_a.pack(anchor="w", padx=8)

        tk.Label(panel_a, text="Morse completo:",
                 font=FONT_SMALL, fg=WHITE_DIM, bg=BG_PANEL).pack(anchor="w", padx=8)
        self.lbl_morse_a = tk.Label(panel_a, text="", font=FONT_SMALL, fg=AMBER, bg=BG_PANEL)
        self.lbl_morse_a.pack(anchor="w", padx=8)

        tk.Label(panel_a, text="Texto decodificado:",
                 font=FONT_SMALL, fg=WHITE_DIM, bg=BG_PANEL).pack(anchor="w", padx=8)
        self.lbl_decoded_a = tk.Label(panel_a, text="", font=FONT_BIG, fg=GREEN_ON, bg=BG_PANEL)
        self.lbl_decoded_a.pack(anchor="w", padx=8)

        # Widget invisible que captura la barra espaciadora
        self.space_area = tk.Text(panel_a, height=1, width=1,
                                  bg=BG_DARK, fg=BG_DARK, insertbackground=BG_DARK,
                                  relief="flat", state="disabled")
        self.space_area.pack(pady=4)
        self.space_area.bind("<KeyPress-space>",   self._on_space_press)
        self.space_area.bind("<KeyRelease-space>", self._on_space_release)

        self.btn_send_a = tk.Button(panel_a, text="✔ Confirmar",
                                    font=FONT_MONO, bg=RED_GLOW, fg=WHITE_FULL,
                                    bd=0, cursor="hand2", pady=8,
                                    command=self._confirm_turn_a, state="disabled")
        self.btn_send_a.pack(pady=6)

        # Panel Jugador B
        panel_b = tk.LabelFrame(center, text=" JUGADOR B — Boton fisico (Maqueta) ",
                                font=FONT_SMALL, fg=GREEN_ON, bg=BG_PANEL, bd=1, relief="solid")
        panel_b.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        tk.Label(panel_b, text="Morse recibido:",
                 font=FONT_SMALL, fg=WHITE_DIM, bg=BG_PANEL).pack(anchor="w", padx=8)
        self.lbl_morse_b = tk.Label(panel_b, text="", font=FONT_SMALL, fg=AMBER, bg=BG_PANEL)
        self.lbl_morse_b.pack(anchor="w", padx=8)

        tk.Label(panel_b, text="Texto decodificado:",
                 font=FONT_SMALL, fg=WHITE_DIM, bg=BG_PANEL).pack(anchor="w", padx=8)
        self.lbl_decoded_b = tk.Label(panel_b, text="", font=FONT_BIG, fg=GREEN_ON, bg=BG_PANEL)
        self.lbl_decoded_b.pack(anchor="w", padx=8)

        self.btn_b_input = tk.Button(panel_b, text=" Iniciar captura B",
                                     font=FONT_SMALL, bg=BG_DARK, fg=AMBER,
                                     bd=0, cursor="hand2", command=self._request_b_input)
        self.btn_b_input.pack(pady=6)

        # Barra de estado
        self.lbl_status = tk.Label(self, text="", font=FONT_SMALL, fg=WHITE_FULL,
                                   bg=BG_DARK, pady=6)
        self.lbl_status.pack(fill="x")

    def _build_led_panel(self, parent):
        for row_label, chars in LED_ROWS:
            row_frame = tk.Frame(parent, bg=BG_PANEL)
            row_frame.pack(pady=3, padx=6, anchor="w")
            tk.Label(row_frame, text=row_label, font=("Courier New", 8),
                     fg=WHITE_DIM, bg=BG_PANEL, width=14).pack(side="left")
            for idx, ch in enumerate(chars):
                # Separador visual entre U1 (primeros 7 LEDs) y U2 (siguientes)
                if idx == 7:
                    tk.Label(row_frame, text="│", font=("Courier New", 10),
                             fg=WHITE_DIM, bg=BG_PANEL).pack(side="left", padx=2)
                cell = tk.Frame(row_frame, bg=BG_DARK, bd=1, relief="solid", width=38, height=44)
                cell.pack(side="left", padx=1)
                cell.pack_propagate(False)
                lbl_char = tk.Label(cell, text=ch, font=("Courier New", 9, "bold"),
                                    fg=AMBER, bg=BG_DARK)
                lbl_char.pack()
                lbl_morse = tk.Label(cell, text=MORSE_MAP.get(ch, ''),
                                     font=("Courier New", 7), fg=WHITE_DIM, bg=BG_DARK)
                lbl_morse.pack()
                self._led_labels[ch] = (lbl_char, lbl_morse, cell)

    def _reset_space_state(self):
        """Reinicia las variables del estado de la barra espaciadora."""
        self._space_down_at  = None
        self._last_release   = None
        self._current_syms   = ""
        self._morse_input    = ""
        if self._space_timer_id:
            self.after_cancel(self._space_timer_id)
        self._space_timer_id = None

    # ── Captura Morse por barra espaciadora (Jugador A) ───────────

    def _on_space_press(self, event):
        """El Jugador A presiono la barra espaciadora."""
        if not self._input_active or self._space_down_at is not None:
            return
        if self._space_timer_id:
            self.after_cancel(self._space_timer_id)
            self._space_timer_id = None
        self._space_down_at = time.time()

    def _on_space_release(self, event):
        """El Jugador A solto la barra espaciadora: clasifica el simbolo."""
        if not self._input_active or self._space_down_at is None:
            return
        duration_ms = (time.time() - self._space_down_at) * 1000
        self._space_down_at = None
        self._last_release  = time.time()
        sym = '.' if duration_ms <= DOT_MAX_MS else '-'
        self._current_syms += sym
        self.lbl_syms_a.config(text=self._current_syms)
        self._space_timer_id = self.after(GAP_CHAR_MS, self._on_char_gap)

    def _on_char_gap(self):
        """Silencio >= GAP_CHAR_MS: decodifica el caracter acumulado."""
        self._space_timer_id = None
        if not self._current_syms:
            return
        decoded = MORSE_DECODE.get(self._current_syms, '?')
        st = self.controller.state_obj
        st.decoded_msg_a  += decoded
        st.input_text_a    = st.decoded_msg_a
        self._morse_input += self._current_syms + ' '
        self._current_syms = ""
        self.lbl_syms_a.config(text="")
        self.lbl_decoded_a.config(text=st.decoded_msg_a)
        self.lbl_morse_a.config(text=self._morse_input)
        self._flash_led(decoded)
        self._space_timer_id = self.after(GAP_WORD_MS - GAP_CHAR_MS, self._on_word_gap)

    def _on_word_gap(self):
        """Silencio >= GAP_WORD_MS: inserta espacio entre palabras."""
        self._space_timer_id = None
        st = self.controller.state_obj
        if st.decoded_msg_a and not st.decoded_msg_a.endswith(' '):
            st.decoded_msg_a += ' '
            self._morse_input += ' '
            self.lbl_decoded_a.config(text=st.decoded_msg_a)
            self.lbl_morse_a.config(text=self._morse_input)
            st.input_text_a = st.decoded_msg_a
        self._space_timer_id = self.after(GAP_DONE_MS - GAP_WORD_MS, self._on_done_gap)

    def _on_done_gap(self):
        """Silencio >= GAP_DONE_MS: fin del mensaje (el jugador confirma manualmente)."""
        self._space_timer_id = None

    # ── Actualizaciones de la UI ──────────────────────────────────

    def _set_phrase_display(self, phrase):
        """Muestra la frase y resalta los LEDs correspondientes en el panel virtual."""
        self.lbl_phrase.config(text=phrase)
        for lbl_char, lbl_morse, cell in self._led_labels.values():
            lbl_char.config(fg=AMBER, bg=BG_DARK)
            lbl_morse.config(fg=WHITE_DIM, bg=BG_DARK)
            cell.config(bg=BG_DARK)
        for ch in phrase.upper():
            if ch in self._led_labels:
                lbl_char, lbl_morse, cell = self._led_labels[ch]
                lbl_char.config(fg="#ff8800", bg="#3a2000")
                lbl_morse.config(fg="#ff8800", bg="#3a2000")
                cell.config(bg="#3a2000")

    def _flash_led(self, char):
        """Parpadea brevemente (300 ms) el LED del caracter en verde al decodificarlo."""
        ch = char.upper() if char else ''
        if not ch or ch not in self._led_labels:
            return
        lbl_char, lbl_morse, cell = self._led_labels[ch]
        lbl_char.config(fg=GREEN_ON, bg="#003a00")
        lbl_morse.config(fg=GREEN_ON, bg="#003a00")
        cell.config(bg="#003a00")
        in_phrase = ch in self.lbl_phrase.cget("text").upper()
        def restore():
            if in_phrase:
                lbl_char.config(fg="#ff8800", bg="#3a2000")
                lbl_morse.config(fg="#ff8800", bg="#3a2000")
                cell.config(bg="#3a2000")
            else:
                lbl_char.config(fg=AMBER, bg=BG_DARK)
                lbl_morse.config(fg=WHITE_DIM, bg=BG_DARK)
                cell.config(bg=BG_DARK)
        self.after(300, restore)

    def _flash_error_led(self):
        """Parpadea el fondo de la frase en rojo por 800 ms para indicar error."""
        self.lbl_phrase.config(bg=RED_ERR)
        self.after(800, lambda: self.lbl_phrase.config(bg=BG_PANEL))

    def _update_round_label(self):
        self.lbl_round.config(text=f"Ronda {self.controller.state_obj.round}")

    def _update_score_display(self):
        st = self.controller.state_obj
        self.lbl_score.config(text=f"A: {st.score_a}   B: {st.score_b}")

    def _update_status(self, msg):
        self.lbl_status.config(text=msg)

    def _clear_inputs(self):
        self.lbl_syms_a.config(text="")
        self.lbl_morse_a.config(text="")
        self.lbl_decoded_a.config(text="")
        self.lbl_morse_b.config(text="")
        self.lbl_decoded_b.config(text="")

    # ── Confirmacion del turno del Jugador A ─────────────────────

    def _confirm_turn_a(self):
        """Calcula puntaje de A, verifica validez y pasa el turno al Jugador B."""
        st = self.controller.state_obj
        if st.current_turn != 'A':
            return
        st.current_turn    = 'B'
        st.turn_start_time = time.time()
        self.btn_send_a.config(state="disabled")
        self.space_area.config(state="disabled")
        self._request_b_input()

        # Decodifica simbolos pendientes antes de confirmar
        if self._current_syms:
            decoded_char = MORSE_DECODE.get(self._current_syms, '?')
            st.decoded_msg_a += decoded_char
            st.input_text_a   = st.decoded_msg_a
            self._current_syms = ""
        if self._space_timer_id:
            self.after_cancel(self._space_timer_id)
            self._space_timer_id = None

        elapsed      = time.time() - st.turn_start_time
        attempt      = st.input_text_a.strip().upper()
        frases_upper = [p.strip().upper() for p in st.phrases]
        word_valid   = attempt in frases_upper

        score = st.calculate_score(st.current_phrase, attempt, elapsed, valid_word=word_valid)
        st.score_a += score
        self._update_score_display()

        if not word_valid:
            self.controller.serial_mgr.send("ERROR")
            self._flash_error_led()
            self._update_status(
                f"A: '{attempt}' ✗ no esta en la lista | +{score} pts — Turno JUGADOR B")
        else:
            self._update_status(f"A: '{attempt}' ✓ | +{score} pts — Turno JUGADOR B")

        self._input_active = False
        st.current_turn    = 'B'
        st.turn_start_time = time.time()
        self.btn_send_a.config(state="disabled")
        self.space_area.config(state="disabled")

    # ── Entrada del Jugador B ────────────────────────────────────

    def _request_b_input(self):
        """Envia el comando INPUT a la Pico para activar la captura del boton fisico."""
        self.controller.serial_mgr.send("INPUT")
        self._update_status("Jugador B: transmite desde la maqueta...")

    def update_player_b_display(self):
        """Actualiza la pantalla con el ultimo caracter recibido del Jugador B."""
        st = self.controller.state_obj
        self.lbl_decoded_b.config(text=st.decoded_msg_b)
        if st.decoded_msg_b:
            last_char = st.decoded_msg_b.rstrip()[-1] if st.decoded_msg_b.rstrip() else ''
            if last_char:
                self._flash_led(last_char)

    def update_morse_hint(self, symbols, player):
        """Actualiza el hint de simbolos Morse del jugador indicado."""
        if player == 'B':
            self.lbl_morse_b.config(text=symbols)

    def on_input_done_b(self):
        """La Pico envio INPUT_DONE: calcula puntaje de B y navega a resultados."""
        st      = self.controller.state_obj
        elapsed = time.time() - st.turn_start_time
        attempt      = st.decoded_msg_b.strip().upper()
        frases_upper = [p.strip().upper() for p in st.phrases]
        word_valid   = attempt in frases_upper

        score = st.calculate_score(st.current_phrase, st.decoded_msg_b, elapsed, valid_word=word_valid)
        st.score_b += score
        self._update_score_display()

        if not word_valid:
            self.controller.serial_mgr.send("ERROR")
            self._flash_error_led()
            self._update_status(f"B: '{st.decoded_msg_b}' ✗ no esta en la lista | +{score} pts")
        else:
            self._update_status(f"B: '{st.decoded_msg_b}' ✓ | +{score} pts")

        self.after(1500, lambda: self.controller.show_frame("ScreenResult"))

# ================================================================
#  Pantalla de resultados
# ================================================================

class ScreenResult(tk.Frame):
    def __init__(self, parent, controller):
        super().__init__(parent, bg=BG_BLACK)
        self.controller = controller
        self._build()

    def _build(self):
        tk.Label(self, text="RESULTADOS",
                 font=("Georgia", 30, "bold"), fg=RED_NEON, bg=BG_BLACK).pack(pady=(50, 10))
        tk.Frame(self, height=2, bg=RED_GLOW).pack(fill="x", padx=60, pady=10)

        self.lbl_winner = tk.Label(self, text="", font=("Georgia", 22, "bold"),
                                   fg=AMBER, bg=BG_BLACK)
        self.lbl_winner.pack(pady=10)

        scores_frame = tk.Frame(self, bg=BG_PANEL, pady=20)
        scores_frame.pack(pady=20, ipadx=40)
        self.lbl_score_a = tk.Label(scores_frame, text="", font=FONT_BIG, fg=RED_NEON, bg=BG_PANEL)
        self.lbl_score_a.pack(pady=8)
        self.lbl_score_b = tk.Label(scores_frame, text="", font=FONT_BIG, fg=GREEN_ON, bg=BG_PANEL)
        self.lbl_score_b.pack(pady=8)

        btn_cfg = dict(font=FONT_BIG, bd=0, cursor="hand2", pady=12)
        tk.Button(self, text="▶  NUEVA RONDA", bg=RED_GLOW, fg=WHITE_FULL,
                  activebackground=RED_NEON, command=self._new_round, **btn_cfg).pack(pady=8)
        tk.Button(self, text="⚙  VOLVER AL MENU", bg=BG_PANEL, fg=AMBER,
                  activebackground=BG_DARK,
                  command=lambda: self.controller.show_frame("ScreenMain"),
                  **btn_cfg).pack(pady=4)

    def on_show(self):
        """Muestra los puntajes finales y determina el ganador."""
        st = self.controller.state_obj
        self.lbl_score_a.config(text=f"JUGADOR A:  {st.score_a} pts")
        self.lbl_score_b.config(text=f"JUGADOR B:  {st.score_b} pts")

        if st.score_a > st.score_b:
            winner, color = "GANA JUGADOR A!", RED_NEON
        elif st.score_b > st.score_a:
            winner, color = "GANA JUGADOR B!", GREEN_ON
        else:
            winner, color = "EMPATE!", AMBER
        self.lbl_winner.config(text=winner, fg=color)

        self.controller.serial_mgr.send("RESET")

    def _new_round(self):
        self.controller.state_obj.round += 1
        self.controller.show_frame("ScreenGame")


# ── Punto de entrada ─────────────────────────────────────────────
if __name__ == "__main__":
    app = StrangerTECApp()
    app.mainloop()