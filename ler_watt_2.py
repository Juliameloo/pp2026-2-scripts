
#!/usr/bin/env python3

import sys
import time
import signal
import struct
import serial
import threading
import subprocess
import re
import csv

from pathlib import Path

# ==========================================
# CONFIGURAÇÕES
# ==========================================

PORT = "COM5"
BAUDRATE = 9600

ODROID_USER = "guest"
ODROID_HOST = "10.32.160.17"

REMOTE_SCRIPT = "/home/guest/run_one.sh"

CLASS = "B"
#REPS = 5
REPS = 5
#BENCHES = ["is", "ep", "cg", "mg", "ft"]
BENCHES = ["bt", "sp", "lu"]

PROJECTS = {
    "NPB-SER": [1],
    "NPB-RUST": [1],
    "NPB-OMP": [1, 2, 3, 4, 5, 6],
    "NPB-RAYON": [1, 2, 3, 4, 5, 6]
}

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "classB-watt"

SUMMARY = OUT / "summary.tsv"

# ==========================================
# CONTROLE
# ==========================================

interrupted = False


def handle_exit(signum, frame):
    global interrupted
    interrupted = True


signal.signal(signal.SIGINT, handle_exit)
signal.signal(signal.SIGTERM, handle_exit)


# ==========================================
# COLETA DO WATTÍMETRO
# ==========================================

def ler_watt(port, out_file, stop_event):

    try:
        ser = serial.Serial(
            port,
            baudrate=BAUDRATE,
            timeout=1.0
        )

    except serial.SerialException as e:
        print(f"[WATT] Erro ao abrir {port}: {e}")
        return

    print(f"[WATT] Coletando: {out_file.name}")

    try:
        with open(out_file, "w", buffering=1) as f:

            f.write(
                "timestamp_epoch,elapsed_s,"
                "voltage_V,current_A,power_W,temp_C\n"
            )

            t0 = time.time()

            while not stop_event.is_set():

                try:
                    ser.write(b"\xF0")

                    data = ser.read(130)

                    if len(data) != 130:
                        ser.reset_input_buffer()
                        continue

                    if data[0:2] != b"\x09\xc9":
                        ser.reset_input_buffer()
                        continue

                    now = time.time()
                    elapsed = now - t0

                    voltage_v = struct.unpack(">H", data[2:4])[0] / 1000
                    current_a = struct.unpack(">H", data[4:6])[0] / 10000
                    power_w = struct.unpack(">I", data[6:10])[0] / 1000
                    temp_c = struct.unpack(">H", data[10:12])[0]

                    f.write(
                        f"{now:.6f},{elapsed:.4f},"
                        f"{voltage_v:.3f},{current_a:.4f},"
                        f"{power_w:.4f},{temp_c}\n"
                    )

                    stop_event.wait(0.2)

                except serial.SerialException as e:
                    print(f"[WATT] Erro: {e}")
                    break

    finally:
        ser.close()
        print(f"[WATT] Finalizado: {out_file.name}")


# ==========================================
# EXECUÇÃO REMOTA
# ==========================================

def executar_odroid(project, bench, threads, log_file):

    comando_remoto = (
        f"bash {REMOTE_SCRIPT} "
        f"{project} {bench} {threads}"
    )

    comando = [
        "ssh",
        
        "odroid",
        comando_remoto
    ]

    with open(log_file, "w") as log:

        processo = subprocess.Popen(
            comando,
            stdout=log,
            stderr=subprocess.STDOUT
        )
    try:
        while processo.poll() is None:

            if interrupted:
                processo.terminate()
                processo.wait()
                return -1

            time.sleep(0.2)

        return processo.returncode
     
    finally:
        if processo.poll() is None:
            processo.kill()
            processo.wait()


# ==========================================
# CÁLCULO DE ENERGIA
# ==========================================

def calcular_energia(watt_file):

    timestamps = []
    powers = []

    with open(watt_file, newline="") as f:

        reader = csv.DictReader(f)

        for row in reader:

            timestamps.append(float(row["timestamp_epoch"]))
            powers.append(float(row["power_W"]))

    if len(timestamps) < 2:
        return "?", "?"

    energy = 0.0
    total_time = 0.0

    for i in range(1, len(timestamps)):

        dt = timestamps[i] - timestamps[i - 1]

        if dt > 0:

            energy += (
                (powers[i - 1] + powers[i]) / 2
            ) * dt

            total_time += dt

    if total_time == 0:
        return "?", "?"

    avg_power = energy / total_time

    return round(energy, 4), round(avg_power, 4)


# ==========================================
# LEITURA DOS RESULTADOS NPB
# ==========================================

def ler_resultados(log_file):

    content = log_file.read_text(
        encoding="utf-8",
        errors="replace"
    )

    def extrair(pattern):

        match = re.search(pattern, content, re.IGNORECASE)

        return match.group(1).strip() if match else "?"

    verification = extrair(
        r"Verification\s*=\s*(\w+)"
    )

    npb_time = extrair(
        r"Time in seconds\s*=\s*([0-9.]+)"
    )

    wall_time = extrair(
        r"elapsed_s=([0-9.]+)"
    )

    mops = extrair(
        r"Mop/s total\s*=\s*([0-9.]+)"
    )

    return verification, npb_time, wall_time, mops


# ==========================================
# SUMMARY
# ==========================================

def salvar_summary(
    project,
    bench,
    threads,
    rep,
    exit_code,
    log_file,
    watt_file
):

    verification, npb_time, wall_time, mops = (
        ler_resultados(log_file)
    )

    energy, avg_power = calcular_energia(watt_file)

    with open(SUMMARY, "a", newline="") as f:

        f.write(
            f"{project}\t{bench.upper()}\t{CLASS}\t"
            f"{threads}\t{rep}\t{exit_code}\t"
            f"{verification}\t{npb_time}\t{wall_time}\t"
            f"{mops}\t{energy}\t{avg_power}\t"
            f"{watt_file.name}\n"
        )


# ==========================================
# EXECUÇÃO DE UMA APLICAÇÃO
# ==========================================

def executar_teste(project, bench, threads, rep):

    folder = OUT / project
    folder.mkdir(parents=True, exist_ok=True)

    name = f"{bench}.{CLASS}.t{threads}.r{rep}"

    log_file = folder / f"{name}.log"
    watt_file = folder / f"{name}.watt.csv"

    # Checkpoint: pula se os dois arquivos existem
    if log_file.exists() and watt_file.exists():
        if log_file.stat().st_size > 0 and watt_file.stat().st_size > 0:
            print(f"[PULANDO] {project} {name}")
            return

    print(
        f"\n[EXECUTANDO] {project} | {bench.upper()} "
        f"| threads={threads} | repetição={rep}"
    )

    stop_event = threading.Event()

    # Inicia coleta
    thread_watt = threading.Thread(
        target=ler_watt,
        args=(PORT, watt_file, stop_event)
    )

    thread_watt.start()

    try:
        time.sleep(2)

        # Executa somente um benchmark no Odroid
        exit_code = executar_odroid(
            project,
            bench,
            threads,
            log_file
        )

        if exit_code == 0:

            salvar_summary(
                project,
                bench,
                threads,
                rep,
                exit_code,
                log_file,
                watt_file
            )

    finally:
        # Finaliza a coleta do wattímetro
        stop_event.set()
        thread_watt.join()


# ==========================================
# MAIN
# ==========================================

def main():

    OUT.mkdir(parents=True, exist_ok=True)

    if not SUMMARY.exists():

        SUMMARY.write_text(
            "project\tbench\tclass\tthreads\trep\t"
            "run_exit\tverification\tnpb_time_s\t"
            "wall_time_s\tmops\tenergy_j\tavg_power_w\t"
            "net_watt_log\n"
        )

    for rep in range(1, REPS + 1):

        for bench in BENCHES:

            for project, thread_list in PROJECTS.items():

                for threads in thread_list:

                    if interrupted:
                        print("\n[INTERRUPÇÃO] Encerrando testes.")
                        return

                    executar_teste(
                        project,
                        bench,
                        threads,
                        rep
                    )

    print("\n[FIM] Todos os testes foram concluídos!")
    print(f"Summary: {SUMMARY}")


if __name__ == "__main__":
    main()
