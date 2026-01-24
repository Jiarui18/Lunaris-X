"""
MicroPython AC220 ground-station pinger.
Configures the radio then repeatedly transmits a short message.

Settings match the example: w 433100 3 9 3 0 (433.100 MHz, RF 9600 bps, max power, UART 9600 8N1).
Update TX_PIN/RX_PIN/UART_PORT to match your wiring.
"""

import time
from machine import UART, Pin

# --- User settings ---
UART_PORT = 1          # UART bus number (e.g. 1 on ESP32)
TX_PIN = 17            # GPIO for TX toward AC220
RX_PIN = 16            # GPIO for RX from AC220

FREQ_KHZ = 433_100     # 418000–455000 kHz; change to your team frequency
RF_RATE_INDEX = 3      # 1=2400, 2=4800, 3=9600, 4=19200 bps
POWER = 9              # 0–9 (9 = 13 dBm / 20 mW max)
UART_INDEX = 3         # 0=1200 ... 3=9600 ... 6=57600 bps
PARITY_INDEX = 0       # 0=8N1, 1=8E1, 2=8O1

TX_INTERVAL = 1.0      # seconds between packets
PAYLOAD_BASE = "PING"  # text to send
COUNT_LIMIT = 0        # 0 = run forever, otherwise stop after N packets
# --- End settings ---

_PARITY_MAP = {
    0: None,
    1: getattr(UART, "EVEN", None),
    2: getattr(UART, "ODD", None),
}
_UART_BAUD_MAP = {0: 1200, 1: 2400, 2: 4800, 3: 9600, 4: 19200, 5: 38400, 6: 57600}


def build_config_command():
    return "w {} {} {} {} {}".format(
        FREQ_KHZ, RF_RATE_INDEX, POWER, UART_INDEX, PARITY_INDEX
    )


def send_config(uart):
    cmd = build_config_command() + "\r\n"
    uart.write(cmd)
    time.sleep(0.2)
    if uart.any():
        resp = uart.readline()
        if resp:
            try:
                print("Radio replied:", resp.decode().strip())
            except Exception:
                print("Radio replied (raw):", resp)
        else:
            print("No reply from radio (blank line).")
    else:
        print("No reply from radio.")


def main():
    uart_baud = _UART_BAUD_MAP.get(UART_INDEX, 9600)
    parity = _PARITY_MAP.get(PARITY_INDEX, None)
    uart = UART(
        UART_PORT,
        baudrate=uart_baud,
        bits=8,
        parity=parity,
        stop=1,
        tx=Pin(TX_PIN),
        rx=Pin(RX_PIN),
        timeout=1000,
        timeout_char=1000,
    )

    print("Configuring radio with:", build_config_command())
    send_config(uart)

    print("Starting transmissions. Ctrl+C to stop.")
    counter = 0
    while True:
        counter += 1
        payload = "{} #{}".format(PAYLOAD_BASE, counter)
        uart.write(payload + "\r\n")
        print("TX", counter, payload)
        if COUNT_LIMIT and counter >= COUNT_LIMIT:
            break
        time.sleep(TX_INTERVAL)


if __name__ == "__main__":
    main()
