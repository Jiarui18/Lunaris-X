#!/usr/bin/env python3
"""AC220 ground station pinger.

Opens the AC220 radio over UART and:
- sends the zzzconfig command matching the ground-station settings
- repeatedly transmits a short payload to prove the RF link

Defaults match the example: w 433100 3 9 3 0 (433.100 MHz, 9600 bps RF, max power, UART 9600 8N1).
"""

import argparse
import sys
import time

try:
    import serial  # type: ignore
except Exception as exc:  # pragma: no cover - dependency missing
    sys.stderr.write(
        "pyserial is required. Install with: pip install pyserial\n"
    )
    raise

RF_RATE_MAP = {1: 2400, 2: 4800, 3: 9600, 4: 19200}
UART_BAUD_MAP = {0: 1200, 1: 2400, 2: 4800, 3: 9600, 4: 19200, 5: 38400, 6: 57600}
PARITY_MAP = {
    0: serial.PARITY_NONE,
    1: serial.PARITY_EVEN,
    2: serial.PARITY_ODD,
}
PARITY_LABEL = {0: "8N1", 1: "8E1", 2: "8O1"}


def build_config_command(args) -> str:
    return f"w {args.frequency} {args.rf_rate_index} {args.power} {args.uart_index} {args.parity_index}"


def send_config(ser, cmd: str) -> str:
    ser.reset_input_buffer()
    ser.reset_output_buffer()
    ser.write((cmd + "\r\n").encode("ascii"))
    ser.flush()
    time.sleep(0.2)
    try:
        return ser.readline().decode("ascii", errors="ignore").strip()
    except Exception:
        return ""


def main() -> int:
    parser = argparse.ArgumentParser(description="Send repeated packets over AC220")
    parser.add_argument("-p", "--port", required=True, help="Serial port (e.g. /dev/ttyUSB0 or COM3)")
    parser.add_argument("--frequency", type=int, default=433100, help="RF frequency in kHz (418000–455000)")
    parser.add_argument("--rf-rate-index", type=int, default=3, help="RF data rate index (1=2400, 2=4800, 3=9600, 4=19200)")
    parser.add_argument("--power", type=int, default=9, help="RF output power (0–9, 9=max)")
    parser.add_argument("--uart-index", type=int, default=3, help="UART baud index (0=1200 ... 3=9600 ... 6=57600)")
    parser.add_argument("--parity-index", type=int, default=0, help="Byte check parity (0=8N1, 1=8E1, 2=8O1)")
    parser.add_argument("--interval", type=float, default=1.0, help="Seconds between packets")
    parser.add_argument("--payload", default="PING", help="Payload base text")
    parser.add_argument("--count", type=int, default=0, help="Stop after N packets (0 = run forever)")
    parser.add_argument("--skip-config", action="store_true", help="Do not send the config command on start")
    args = parser.parse_args()

    uart_baud = UART_BAUD_MAP.get(args.uart_index, 9600)
    parity = PARITY_MAP.get(args.parity_index, serial.PARITY_NONE)
    rf_rate = RF_RATE_MAP.get(args.rf_rate_index, 9600)

    print(
        f"Opening {args.port} at {uart_baud} bps {PARITY_LABEL.get(args.parity_index, '8N1')} "
        f"(RF {args.frequency} kHz @ {rf_rate} bps, power {args.power})"
    )

    try:
        ser = serial.Serial(
            args.port,
            baudrate=uart_baud,
            bytesize=serial.EIGHTBITS,
            parity=parity,
            stopbits=serial.STOPBITS_ONE,
            timeout=1,
            write_timeout=1,
        )
    except Exception as exc:
        sys.stderr.write(f"Failed to open serial port: {exc}\n")
        return 1

    with ser:
        if not args.skip_config:
            cfg_cmd = build_config_command(args)
            print(f"Sending config: {cfg_cmd!r}")
            reply = send_config(ser, cfg_cmd)
            if reply:
                print(f"Radio replied: {reply}")
            else:
                print("No reply from radio after config command (continuing).")

        print("Beginning transmissions. Ctrl+C to stop.")
        counter = 0
        try:
            while True:
                counter += 1
                payload = f"{args.payload} #{counter}"
                ser.write((payload + "\r\n").encode("ascii"))
                ser.flush()
                print(f"TX {counter}: {payload}")
                if args.count and counter >= args.count:
                    break
                time.sleep(args.interval)
        except KeyboardInterrupt:
            print("\nStopped by user.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
