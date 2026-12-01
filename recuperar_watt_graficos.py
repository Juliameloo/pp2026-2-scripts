import glob
import os
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.ticker import AutoMinorLocator

# ==========================================
# ESTILO (formal, igual para tempo, memória e CPU)
# ==========================================
plt.rcParams['font.family'] = 'sans-serif'
plt.rcParams['font.size'] = 10
plt.rcParams['axes.labelsize'] = 10
plt.rcParams['axes.labelweight'] = 'bold'
plt.rcParams['axes.titlesize'] = 12
plt.rcParams['axes.titleweight'] = 'bold'
plt.rcParams['axes.grid'] = True
plt.rcParams['grid.linestyle'] = '--'
plt.rcParams['grid.alpha'] = 0.4
plt.rcParams['legend.fontsize'] = 9

CLASSE = 'B'
PLACA = 'Odroid N2+'
PASTA_SAIDA = 'graficos'

# Projetos utilizados nos gráficos anteriores e no gráfico de energia
PROJETOS = {
    'NPB-OMP':   ('C++ (OpenMP)', '#1A56B0'),   
    'NPB-RAYON': ('Rust (Rayon)', "#E91E54"), 
}

# Projetos utilizados somente no gráfico de potência média
PROJETOS_WATT = {

    'NPB-OMP': ('C++ (OpenMP)', '#1A56B0'),   
    'NPB-RAYON': ('Rust (Rayon)', "#E91E54"), 
}


def ler_resumo(caminho, coluna_valor):
    """Lê o resumo original e mantém apenas execuções NPB confirmadas."""
    df = pd.read_csv(caminho, sep='\t')
    df[coluna_valor] = pd.to_numeric(
        df[coluna_valor].astype(str).str.rstrip('%'), errors='coerce'
    )
    df = df[df['run_exit'] == 0].dropna(subset=[coluna_valor])
    if 'verification' in df.columns:
        df = df[df['verification'].astype(str).str.upper() == 'SUCCESSFUL']
    return df


def ler_resumo_com_recuperados(caminho_original, caminho_recuperado,
                               coluna_valor):
    """Combina execuções confirmadas com medições recuperadas de SP/BT/LU."""
    original = ler_resumo(caminho_original, coluna_valor)
    if not os.path.exists(caminho_recuperado):
        print(f"   ! Resumo recuperado não encontrado: {caminho_recuperado}")
        return original

    rec = pd.read_csv(caminho_recuperado, sep='\t')
    rec[coluna_valor] = pd.to_numeric(rec[coluna_valor], errors='coerce')
    rec = rec.dropna(subset=[coluna_valor])

    # Marca a origem: as medições recuperadas não foram validadas pelos logs.
    original['origem_dado'] = 'SUMMARY_ORIGINAL_VALIDADO'
    rec['origem_dado'] = 'RECUPERADO_NAO_VALIDADO_PELO_LOG'

    chaves = ['project', 'bench', 'class', 'threads', 'rep']
    existentes = set(map(tuple, original[chaves].astype(str).to_numpy()))
    rec = rec[~rec[chaves].astype(str).apply(tuple, axis=1).isin(existentes)]

    combinado = pd.concat([original, rec], ignore_index=True, sort=False)
    print(f"   -> {len(original)} registros originais válidos + "
          f"{len(rec)} medições recuperadas para {coluna_valor}.")
    return combinado


def salvar(fig, arquivo):
    caminho = os.path.join(PASTA_SAIDA, arquivo)
    try:
        fig.savefig(caminho, bbox_inches='tight')
    except PermissionError:
        print(f"   ! Não consegui gravar '{caminho}'. "
              "Feche esse PDF (leitor, navegador ou VS Code) e rode de novo.")
    plt.close(fig)


def grafico_por_benchmark(df, coluna, titulo, ylabel, prefixo, desvio=False):
    """Um PDF para cada benchmark: valor x número de threads.
    Com desvio=True, desenha o desvio padrão como barras de erro."""
    todas_threads = sorted(df['threads'].unique())

    for bench in sorted(df['bench'].unique()):
        sub = df[df['bench'] == bench]
        fig, ax = plt.subplots(figsize=(8, 5))

        for projeto, (rotulo, cor) in PROJETOS.items():
            dados = sub[sub['project'] == projeto]
            if dados.empty:
                continue
            grupo = dados.groupby('threads')[coluna]
            media = grupo.mean().sort_index()
            if desvio:
                dp = grupo.std().sort_index().fillna(0)
                ax.errorbar(media.index, media.values, yerr=dp.values,
                            color=cor, linewidth=2.4, capsize=4,
                            elinewidth=1.4, capthick=1.4, label=rotulo)
            else:
                ax.plot(media.index, media.values, color=cor,
                        linewidth=2.4, label=rotulo)

        ax.set_xticks(todas_threads)

        # grade pontilhada + marcas nos eixos (também em cima e à direita)
        ax.yaxis.set_minor_locator(AutoMinorLocator(4))
        ax.grid(which='major', linestyle=':', color='gray', alpha=0.8)
        ax.grid(which='minor', axis='y', linestyle=':', color='gray',
                alpha=0.35)
        ax.tick_params(which='both', direction='in', top=True, right=True)
        ax.tick_params(which='major', length=6)
        ax.tick_params(which='minor', length=3)

        ax.set_title(titulo.format(bench=bench))
        ax.set_xlabel('Number of Threads')
        ax.set_ylabel(ylabel)
        # legenda fora da área do gráfico (embaixo), para não cobrir as linhas
        ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.16), ncol=2,
                  frameon=True, facecolor='white', framealpha=1)
        fig.tight_layout()
        salvar(fig, f'{prefixo}_{bench}.pdf')


def barras_por_benchmark(df, coluna, titulo, ylabel, prefixo,
                         projetos_config=None):
    """Um PDF de barras agrupadas para cada benchmark: valor x threads."""
    todas_threads = sorted(df['threads'].unique())

    if projetos_config is None:
        projetos_config = PROJETOS

    projetos = list(projetos_config.items())
    largura = 0.5 / len(projetos)   # largura total do grupo

    for bench in sorted(df['bench'].unique()):
        sub = df[df['bench'] == bench]
        fig, ax = plt.subplots(figsize=(8, 5))

        for i, (projeto, (rotulo, cor)) in enumerate(projetos):
            dados = sub[sub['project'] == projeto]
            if dados.empty:
                continue
            # Mediana entre as repetições: reduz a influência de leituras
            # anormalmente longas sem excluir registros do arquivo.
            media = (dados.groupby('threads')[coluna].median()
                     .reindex(todas_threads))
            deslocamento = (i - (len(projetos) - 1) / 2) * largura
            posicoes = [k + deslocamento for k in range(len(todas_threads))]
            ax.bar(posicoes, media.values, width=largura, color=cor,
                   edgecolor='black', linewidth=0.5, label=rotulo)

        ax.set_xticks(range(len(todas_threads)))
        ax.set_xticklabels(todas_threads)
        ax.set_axisbelow(True)
        ax.grid(axis='x', visible=False)
        ax.grid(axis='y', which='major', linestyle=':', color='gray',
                alpha=0.8)
        ax.tick_params(axis='y', which='both', direction='in', right=True)

        ax.set_title(titulo.format(bench=bench))
        ax.set_xlabel('Number of Threads')
        ax.set_ylabel(ylabel)
        ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.16), ncol=2,
                  frameon=True, facecolor='white', framealpha=1)
        fig.tight_layout()
        salvar(fig, f'{prefixo}_{bench}.pdf')


def processar(caminho, coluna, titulo, ylabel, prefixo, nome,
              barras=False, desvio=False, projetos_config=None,
              caminho_recuperado=None):
    if not os.path.exists(caminho):
        print(f"-> Arquivo de {nome} não encontrado em '{caminho}'. Pulando...")
        return
    print(f"-> Processando {nome} de '{caminho}'...")
    if caminho_recuperado:
        df = ler_resumo_com_recuperados(caminho, caminho_recuperado, coluna)
    else:
        df = ler_resumo(caminho, coluna)

    if barras:
        barras_por_benchmark(df, coluna, titulo, ylabel, prefixo,
                             projetos_config)
    else:
        grafico_por_benchmark(df, coluna, titulo, ylabel, prefixo, desvio)


if __name__ == '__main__':
    os.makedirs(PASTA_SAIDA, exist_ok=True)

    print("=== Iniciando geração dos gráficos do wattímetro ===")

    base = f'Class {CLASSE} ({PLACA})'
    resumo_original = 'classB-watt/summary.tsv'
    resumo_recuperado = 'classB-watt/summary_watt_recuperado.tsv'

    # Energia: barras, somente versões paralelas, como no padrão anterior.
    processar(resumo_original, 'energy_j',
              '{bench} Energy Consumption Comparison - ' + base,
              'Energy Consumption [J]', 'energia', 'energia',
              barras=True, projetos_config=PROJETOS,
              caminho_recuperado=resumo_recuperado)

    # Potência média: barras com versões seriais e paralelas.
    processar(resumo_original, 'avg_power_w',
              '{bench} Average Power Comparison - ' + base,
              'Average Power [W]', 'potencia', 'potência',
              barras=True, projetos_config=PROJETOS_WATT,
              caminho_recuperado=resumo_recuperado)

    print(f"=== Finalizado! PDFs em '{PASTA_SAIDA}/' ===")
    print("As barras representam a mediana das repetições por número de threads.")
    print("Isso reduz a influência de medições atípicas sem apagar os dados originais.")
    print("ATENÇÃO: medições recuperadas não comprovam, por si só, que o benchmark terminou com sucesso.")
