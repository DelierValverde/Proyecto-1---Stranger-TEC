#  StrangerTEC Morse Translator
#  Proyecto 1 | MicroPython  |  Fundamentos de la programación  |  I Semestre 2026

import machine
import utime
import network
import socket

# ── Credenciales WiFi ────────────────────────────────────────────
WIFI_SSID     = "Snow"
WIFI_PASSWORD = "Snow_CR64"
TCP_PORT      = 5000

# ── Pines de los registros de corrimiento SN74HC164N ─────────────
SR_DATA = machine.Pin(27, machine.Pin.OUT)  # Datos -> P1 del primer HC164
SR_CLK  = machine.Pin(26, machine.Pin.OUT)  # Reloj compartido por ambos HC164

# ── LEDs directos desde GPIO (con resistencia 220Ω cada uno) ─────
LED14 = machine.Pin(15, machine.Pin.OUT)  # Indicador fila 1 / feedback del boton
LED15 = machine.Pin(14, machine.Pin.OUT)  # Indicador fila 2
LED16 = machine.Pin(13, machine.Pin.OUT)  # Indicador fila 3

# ── Boton pulsador (pull-down externo de 10kΩ ya instalado en placa) ─
BUTTON = machine.Pin(16, machine.Pin.IN, machine.Pin.PULL_DOWN)

# ── Buzzer con PWM ────────────────────────────────────────────────
_BUZZER_PIN = machine.Pin(11, machine.Pin.OUT)
_BUZZER_PIN.value(0)
buzzer_pwm  = machine.PWM(_BUZZER_PIN)
buzzer_pwm.freq(700)   # 700 Hz: tono tipico de telegrafo Morse
buzzer_pwm.duty_u16(0) # Empieza apagado

# ── Variables de red ──────────────────────────────────────────────
_client_sock = None   # Socket del cliente conectado (None = sin cliente)
_client_buf  = b""    # Buffer acumulador de bytes TCP

# ── Velocidad Morse ───────────────────────────────────────────────
UNIT_MS = 200   # Duracion de 1 unidad Morse en ms (A=200, B=300)

# ================================================================
#  BUZZER
# ================================================================

def buzzer_on():
    """Activa el buzzer al 50% de duty cycle."""
    buzzer_pwm.duty_u16(32768)

def buzzer_off():
    """Desactiva el buzzer."""
    buzzer_pwm.duty_u16(0)

# ================================================================
#  TABLA MORSE
# ================================================================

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

# ================================================================
#  MAPA DE LEDS 
# ================================================================

CHAR_TO_BIT = {
    # Fila 1: A C E G I K M  (columnas 0-6)  | P R T V X Z (columnas 7-12)
    'A': 0,  'C': 1,  'E': 2,  'G': 3,  'I': 4,  'K': 5,  'M': 6,
    'P': 7,  'R': 8,  'T': 9,  'V': 10, 'X': 11, 'Z': 12,
    # Fila 2: B D F H J L N  (columnas 0-6)  | O Q S U W Y (columnas 7-12)
    'B': 0,  'D': 1,  'F': 2,  'H': 3,  'J': 4,  'L': 5,  'N': 6,
    'O': 7,  'Q': 8,  'S': 9,  'U': 10, 'W': 11, 'Y': 12,
    # Fila 3: 0 1 2 3 4 5    (columnas 0-5)  | 6 7 8 9 - + (columnas 6-11)
    '0': 0,  '1': 1,  '2': 2,  '3': 3,  '4': 4,  '5': 5,
    '6': 6,  '7': 7,  '8': 8,  '9': 9,  '-': 10, '+': 11,
}

# Fila del panel (controla cual LED de estado se enciende)
CHAR_TO_ROW = {
    'A': 1, 'C': 1, 'E': 1, 'G': 1, 'I': 1, 'K': 1, 'M': 1,
    'P': 1, 'R': 1, 'T': 1, 'V': 1, 'X': 1, 'Z': 1,
    'B': 2, 'D': 2, 'F': 2, 'H': 2, 'J': 2, 'L': 2, 'N': 2,
    'O': 2, 'Q': 2, 'S': 2, 'U': 2, 'W': 2, 'Y': 2,
    '0': 3, '1': 3, '2': 3, '3': 3, '4': 3, '5': 3,
    '6': 3, '7': 3, '8': 3, '9': 3, '-': 3, '+': 3,
}

# ================================================================
#  Registros de corrimiento
# ================================================================

def shift_send_16(word_val):
    """
    Envia 16 bits al par de SN74HC164N en cascada, MSB primero.
    Los primeros 8 bits viajan por U1 hacia U2; los ultimos 8 quedan en U1.
    Cada bit se coloca en SR_DATA y se genera un pulso en SR_CLK.
    """
    SR_CLK.value(0)
    for i in range(15, -1, -1):
        SR_DATA.value((word_val >> i) & 1)
        SR_CLK.value(1)
        utime.sleep_us(2)
        SR_CLK.value(0)
        utime.sleep_us(2)

def all_leds_off():
    """Apaga todos los LEDs del panel y los tres LEDs de estado."""
    shift_send_16(0x0000)
    LED14.value(0)
    LED15.value(0)
    LED16.value(0)
    buzzer_off()

def set_row_leds(char):
    """Enciende el LED de estado correspondiente a la fila del caracter."""
    row = CHAR_TO_ROW.get(char.upper(), 0)
    LED14.value(1 if row == 1 else 0)
    LED15.value(1 if row == 2 else 0)
    LED16.value(1 if row == 3 else 0)

def light_char(char):
    """
    Enciende el LED de columna del caracter en los registros.
    Posicion 0 corresponde al bit 15 (LED1); posicion N al bit (15-N).
    """
    c       = char.upper()
    bit_pos = CHAR_TO_BIT.get(c, None)
    if bit_pos is None:
        shift_send_16(0x0000)
        return
    shift_send_16(1 << (15 - bit_pos))

# ================================================================
#  PRESENTACION DE FRASE EN LEDS
# ================================================================

def display_char_on_leds(char, unit_ms):
    """
    Enciende el LED del caracter durante 3 unidades Morse, luego lo apaga.
    Si el caracter es espacio, solo espera 7 unidades (separacion de palabra).
    """
    c = char.upper()
    if c == ' ':
        all_leds_off()
        utime.sleep_ms(unit_ms * 7)
        return
    set_row_leds(c)
    light_char(c)
    utime.sleep_ms(unit_ms * 3)
    all_leds_off()
    utime.sleep_ms(unit_ms * 3)

def display_phrase_on_leds(phrase, unit_ms):
    """Muestra cada caracter de la frase en el panel secuencialmente."""
    words = phrase.upper().split(' ')
    for wi, word in enumerate(words):
        for char in word:
            display_char_on_leds(char, unit_ms)
        if wi < len(words) - 1:
            utime.sleep_ms(unit_ms * 4)  # 3 ya esperados + 4 extra = 7 unidades totales

# ================================================================
#  REPRODUCCION EN BUZZER
# ================================================================

def play_morse_char(char, unit_ms):
    """
    Reproduce el codigo Morse de un caracter.
    Punto = 1 unidad  |  Raya = 3 unidades  |  Entre simbolos = 1 unidad de silencio.
    """
    pattern = MORSE_MAP.get(char.upper(), None)
    if pattern is None:
        return
    for i, sym in enumerate(pattern):
        buzzer_on()
        utime.sleep_ms(unit_ms if sym == '.' else unit_ms * 3)
        buzzer_off()
        if i < len(pattern) - 1:
            utime.sleep_ms(unit_ms)
    buzzer_off()

def play_phrase_buzzer(phrase, unit_ms):
    """
    Reproduce toda la frase en el buzzer.
    Entre letras de una misma palabra: 2 unidades de silencio.
    Entre palabras: 6 unidades de silencio.
    """
    words = phrase.upper().split(' ')
    for wi, word in enumerate(words):
        for ci, char in enumerate(word):
            play_morse_char(char, unit_ms)
            if ci < len(word) - 1:
                utime.sleep_ms(unit_ms * 2)
        if wi < len(words) - 1:
            utime.sleep_ms(unit_ms * 6)
    buzzer_off()

# ================================================================
#  CAPTURA DE ENTRADA POR BOTON (Jugador B)
# ================================================================

def detect_press():
    """
    Detecta una pulsacion del boton y mide su duracion.
    Retorna '.' si presion corta (<2 unidades), '-' si larga, None si no hay presion.
    """
    if BUTTON.value() == 0:
        return None
    buzzer_on()
    t_start = utime.ticks_ms()
    while BUTTON.value() == 1:
        utime.sleep_ms(5)
    buzzer_off()
    duration = utime.ticks_diff(utime.ticks_ms(), t_start)
    return '.' if duration < UNIT_MS * 2 else '-'

def read_morse_input():
    """
    Bucle de captura Morse por boton fisico.
    - 3 unidades de silencio: decodifica el caracter y lo envia a la PC.
    - 7 unidades de silencio: envia WORD_SEP (espacio entre palabras).
    - 20 unidades de silencio: fin de la entrada (sale del bucle).
    """
    current_symbols = ''
    last_event_ms   = utime.ticks_ms()
    char_decoded    = False
    word_sent       = False
    any_char_sent   = False

    while True:
        sym = detect_press()

        if sym is not None:
            current_symbols += sym
            last_event_ms    = utime.ticks_ms()
            char_decoded     = False
            word_sent        = False
        else:
            elapsed = utime.ticks_diff(utime.ticks_ms(), last_event_ms)

            if elapsed >= UNIT_MS * 3 and current_symbols and not char_decoded:
                decoded = MORSE_DECODE.get(current_symbols, '?')
                net_send('MORSE:' + current_symbols)
                net_send('CHAR:'  + decoded)
                current_symbols = ''
                char_decoded    = True
                word_sent       = False
                any_char_sent   = True
                last_event_ms   = utime.ticks_ms()

            elif (elapsed >= UNIT_MS * 7 and not current_symbols
                  and char_decoded and not word_sent):
                net_send('WORD_SEP')
                word_sent     = True
                last_event_ms = utime.ticks_ms()

            elif elapsed >= UNIT_MS * 20 and not current_symbols:
                break

        utime.sleep_ms(10)

# ================================================================
#  WIFI
# ================================================================

def connect_wifi():
    """
    Conecta la Pico W al WiFi. Espera hasta 15 segundos.
    Retorna la IP asignada por el router.
    """
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        wlan.connect(WIFI_SSID, WIFI_PASSWORD)
        for _ in range(150):
            if wlan.isconnected():
                break
            utime.sleep_ms(100)
    if not wlan.isconnected():
        raise RuntimeError("No se pudo conectar al WiFi")
    return wlan.ifconfig()[0]

def start_server(ip):
    """
    Crea un socket TCP no bloqueante en la IP y puerto dados.
    Retorna el socket servidor listo para aceptar conexiones.
    """
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((ip, TCP_PORT))
    srv.listen(1)
    srv.setblocking(False)
    return srv

def net_send(msg):
    """Envia un mensaje de texto a la PC (con salto de linea al final)."""
    global _client_sock
    if _client_sock is None:
        return
    try:
        _client_sock.send((msg + '\n').encode())
    except Exception:
        _client_sock = None

def net_recv():
    """
    Lee un comando de la PC sin bloquear el programa.
    Usa _client_buf para acumular datos hasta tener una linea completa.
    Retorna (cmd, data) o (None, None) si no hay mensaje completo.
    """
    global _client_sock, _client_buf
    if _client_sock is None:
        return None, None
    try:
        chunk = _client_sock.recv(256)
        if chunk:
            _client_buf += chunk
        elif chunk == b'':
            _client_sock = None
            _client_buf  = b""
            return None, None
    except OSError:
        pass

    if b'\n' not in _client_buf:
        return None, None

    line, _, _client_buf = _client_buf.partition(b'\n')
    line = line.decode('utf-8','ignore').strip()
    if not line:
        return None, None

    if ':' in line:
        cmd, _, data = line.partition(':')
        return cmd.upper(), data
    return line.upper(), ''

# ================================================================
#  BUCLE PRINCIPAL
# ================================================================

def main():
    global _client_sock, _client_buf, UNIT_MS

    all_leds_off()
    buzzer_off()

    ip  = connect_wifi()
    srv = start_server(ip)

    while True:
        # Aceptar conexion entrante si no hay cliente activo
        if _client_sock is None:
            try:
                conn, addr = srv.accept()
                conn.setblocking(False)
                _client_sock = conn
                _client_buf  = b""
                net_send('READY')
            except OSError:
                utime.sleep_ms(40)
                continue

        # Leer comando de la PC
        cmd, data = net_recv()
        if cmd is None:
            utime.sleep_ms(40)
            continue

        # Procesar el comando
        if cmd == 'PHRASE':
            display_phrase_on_leds(data, UNIT_MS)
            all_leds_off()
            net_send('PHRASE_DONE')

        elif cmd == 'BUZZER':
            play_phrase_buzzer(data, UNIT_MS)
            net_send('BUZZER_DONE')

        elif cmd == 'INPUT':
            read_morse_input()
            net_send('INPUT_DONE')

        elif cmd == 'UNIT':
            val = data.strip()
            UNIT_MS = 200 if val == 'A' else 300
            net_send('UNIT_OK:' + val)

        elif cmd == 'RESET':
            all_leds_off()
            net_send('RESET_OK')

        elif cmd == 'PING':
            net_send('PONG')

        utime.sleep_ms(40)


if __name__ == '__main__':
    main()