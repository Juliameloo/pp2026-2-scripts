#!/usr/bin/env python3
"""Recupera métricas do wattímetro para SP, BT e LU.

Lê classB-watt/<PROJETO>/*.watt.csv e gera:
- classB-watt/summary_watt_recuperado.tsv: medições aproveitadas;
- classB-watt/summary_watt_descartados.tsv: medições descartadas por duração.

Não altera os CSVs nem o summary.tsv original.
"""

import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PASTA_WATT = ROOT / "classB-watt"
SUMMARY_ORIGINAL = PASTA_WATT / "summary.tsv"
SUMMARY_RECUPERADO = PASTA_WATT / "summary_watt_recuperado.tsv"
SUMMARY_DESCARTADOS = PASTA_WATT / "summary_watt_descartados.tsv"

CLASSE = "B"
BENCHMARKS = {"SP", "BT", "LU"}
PROJETOS = {"NPB-SER", "NPB-RUST", "NPB-OMP", "NPB-RAYON"}

# Nas medições observadas, a maior parte das capturas normais ficou perto de
# 2 a 7,4 s. Capturas acima de 8 s são separadas para revisão, pois podem
# incluir tempo ocioso/espera de SSH junto com a execução do benchmark.
# É um filtro de qualidade da captura, não uma validação do benchmark.
DURACAO_MAXIMA_S = 8.0

CAMPOS_SAIDA = [
    "project", "bench", "class", "threads", "rep",
    "energy_j", "avg_power_w", "net_watt_log",
    "samples", "measured_duration_s", "measurement_status"
]
CAMPOS_DESCARTADOS = CAMPOS_SAIDA + ["discard_reason"]


def ler_chaves_existentes(caminho):
    """Identifica medições já presentes no resumo original."""
    chaves = set()
    if not caminho.exists():
        return chaves

    with caminho.open("r", newline="", encoding="utf-8-sig") as arquivo:
        leitor = csv.DictReader(arquivo, delimiter="\t")
        for linha in leitor:
            try:
                chaves.add((
                    linha["project"].strip(),
                    linha["bench"].strip().upper(),
                    int(linha["threads"]),
                    int(linha["rep"]),
                ))
            except (KeyError, TypeError, ValueError):
                continue
    return chaves


def calcular_energia(caminho_csv):
    """Integra a potência pelo método dos trapézios."""
    timestamps = []
    potencias = []

    with caminho_csv.open("r", newline="", encoding="utf-8-sig") as arquivo:
        leitor = csv.DictReader(arquivo)
        campos = leitor.fieldnames or []
        if "timestamp_epoch" not in campos or "power_W" not in campos:
            raise ValueError("CSV não contém timestamp_epoch e power_W")

        for linha in leitor:
            try:
                timestamps.append(float(linha["timestamp_epoch"]))
                potencias.append(float(linha["power_W"]))
            except (TypeError, ValueError):
                continue

    if len(timestamps) < 2:
        raise ValueError(f"apenas {len(timestamps)} leitura(s) válida(s)")

    energia = 0.0
    tempo_total = 0.0
    for i in range(1, len(timestamps)):
        dt = timestamps[i] - timestamps[i - 1]
        if dt > 0:
            energia += ((potencias[i - 1] + potencias[i]) / 2) * dt
            tempo_total += dt

    if tempo_total <= 0:
        raise ValueError("intervalo de medição inválido (tempo total zero)")

    return energia, energia / tempo_total, len(timestamps), tempo_total


def identificar_arquivo(caminho):
    """Espera nomes como bt.B.t1.r1.watt.csv."""
    padrao = re.fullmatch(
        r"(?P<bench>[a-zA-Z]+)\.B\.t(?P<threads>\d+)\.r(?P<rep>\d+)\.watt\.csv",
        caminho.name,
    )
    if not padrao:
        return None
    return (
        padrao.group("bench").upper(),
        int(padrao.group("threads")),
        int(padrao.group("rep")),
    )


def main():
    if not PASTA_WATT.is_dir():
        raise SystemExit(f"Pasta não encontrada: {PASTA_WATT}")

    existentes = ler_chaves_existentes(SUMMARY_ORIGINAL)
    recuperados = []
    descartados = []
    erros = []
    encontrados = 0
    ja_no_resumo = 0

    for projeto in sorted(PROJETOS):
        pasta_projeto = PASTA_WATT / projeto
        if not pasta_projeto.is_dir():
            print(f"[AVISO] Pasta não encontrada: {pasta_projeto}")
            continue

        for caminho_csv in sorted(pasta_projeto.glob("*.watt.csv")):
            identificacao = identificar_arquivo(caminho_csv)
            if identificacao is None:
                continue

            bench, threads, rep = identificacao
            if bench not in BENCHMARKS:
                continue

            encontrados += 1
            chave = (projeto, bench, threads, rep)
            if chave in existentes:
                ja_no_resumo += 1
                continue

            try:
                energia, potencia_media, amostras, duracao = calcular_energia(caminho_csv)
                registro = {
                    "project": projeto,
                    "bench": bench,
                    "class": CLASSE,
                    "threads": threads,
                    "rep": rep,
                    "energy_j": f"{energia:.6f}",
                    "avg_power_w": f"{potencia_media:.6f}",
                    "net_watt_log": caminho_csv.name,
                    "samples": amostras,
                    "measured_duration_s": f"{duracao:.6f}",
                    "measurement_status": "RECUPERADO_NAO_VALIDADO_PELO_LOG",
                }

                if duracao > DURACAO_MAXIMA_S:
                    registro["measurement_status"] = "DESCARTADO_DURACAO_ANORMAL"
                    registro["discard_reason"] = (
                        f"Duração {duracao:.2f}s acima do limite de "
                        f"{DURACAO_MAXIMA_S:.2f}s"
                    )
                    descartados.append(registro)
                else:
                    recuperados.append(registro)

            except (OSError, ValueError, KeyError) as erro:
                erros.append((caminho_csv, str(erro)))

    with SUMMARY_RECUPERADO.open("w", newline="", encoding="utf-8") as arquivo:
        escritor = csv.DictWriter(
            arquivo, fieldnames=CAMPOS_SAIDA, delimiter="\t", lineterminator="\n"
        )
        escritor.writeheader()
        escritor.writerows(recuperados)

    with SUMMARY_DESCARTADOS.open("w", newline="", encoding="utf-8") as arquivo:
        escritor = csv.DictWriter(
            arquivo, fieldnames=CAMPOS_DESCARTADOS, delimiter="\t", lineterminator="\n"
        )
        escritor.writeheader()
        escritor.writerows(descartados)

    print("\n=== Recuperação concluída ===")
    print(f"CSV(s) SP/BT/LU encontrados: {encontrados}")
    print(f"Já presentes no summary.tsv: {ja_no_resumo}")
    print(f"Medições recuperadas e aproveitadas: {len(recuperados)}")
    print(f"Medições separadas por duração acima de {DURACAO_MAXIMA_S:.1f}s: {len(descartados)}")
    print(f"CSV(s) com erro/leituras insuficientes: {len(erros)}")
    print(f"Resumo recuperado: {SUMMARY_RECUPERADO}")
    print(f"Medições descartadas para revisão: {SUMMARY_DESCARTADOS}")

    if descartados:
        print("\nMedições descartadas (confira antes de usar no relatório):")
        for item in descartados:
            print(f" - {item['project']} {item['bench']} t{item['threads']} "
                  f"r{item['rep']}: {item['measured_duration_s']} s")

    if erros:
        print("\nArquivos com erro:")
        for caminho, motivo in erros:
            print(f" - {caminho.name}: {motivo}")

    print(
        "\nATENÇÃO: o limite de duração é um filtro heurístico para separar "
        "capturas suspeitas; não comprova que as medições restantes correspondem "
        "a benchmarks concluídos com sucesso. Os CSVs e summary.tsv original "
        "não foram alterados."
    )


if __name__ == "__main__":
    main()
