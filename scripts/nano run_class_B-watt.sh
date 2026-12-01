#!/usr/bin/env bash
# NPB classe B na borda: SER/OMP (C++) e RUST/RAYON (Rust), 1..6 threads, 10 repetições.
# Sincronizado pelo relógio do Odroid + Checkpoint blindado contra Ctrl+C.
#salva resultados e o tempo em watt_temp_save

ROOT=$(cd "$(dirname "$0")" && pwd)
SRC=$ROOT/src
OUT=$ROOT/classB
CLASS=B
REPS=5
BENCHES="is ep cg mg ft bt sp lu"
SUMMARY=$OUT/summary.tsv
BT_PORT="/dev/rfcomm0"

mkdir -p "$OUT"

# Cabeçalho  (nomes das colunas):
[ -f "$SUMMARY" ] || echo -e "project\tbench\tclass\tthreads\trep\trun_exit\tverification\tnpb_time_s\twall_time_s\tmops\tenergy_j\tavg_power_w\tnet_watt_log" > "$SUMMARY"

record() { # $1:project $2:bench $3:threads $4:rep $5:exit $6:log $7:watt_log
  local ver npb_t wall_t mops energy_j avg_w
  
  ver=$(grep -iE 'Verification *=' "$6" | head -1 | awk -F= '{gsub(/ /,"",$2);print $2}')
  npb_t=$(grep -iE 'Time in seconds' "$6" | head -1 | awk -F= '{gsub(/ /,"",$2);print $2}')
  wall_t=$(grep -iE 'elapsed_s' "$6" | head -1 | awk -F= '{print $2}' | tr -d '[:space:]')
  mops=$(grep -iE 'Mop/s total' "$6" | head -1 | awk -F= '{gsub(/ /,"",$2);print $2}')

  # Integra potência (W) pelo tempo (s) usando o timestamp do Odroid no CSV (regra dos trapézios)
 
  if [ -s "$7" ]; then
    read -r energy_j avg_w < <(awk -F',' '  #read -r: capturar os valores e salvar em bash e depois summary
      NR == 2 { prev_t = $1; prev_w = $5; sum_e = 0; sum_t = 0 } 
      NR > 2  {
        dt = $1 - prev_t 
        if (dt > 0) {
          sum_e += ((prev_w + $5) / 2.0) * dt 
          sum_t += dt  ##soma total do tempo decorrido
        }
        prev_t = $1
        prev_w = $5
      }
      END {
        if (sum_t > 0) printf "%.4f %.4f\n", sum_e, (sum_e / sum_t)
        else print "? ?"
      }
    ' "$7")
  else
    energy_j="?"
    avg_w="?"
  fi
  # Garante que cada variável tenha apenas um "?" válido se vier vazia ou com lixo
  [[ "$energy_j" =~ ^[0-9]+(\.[0-9]+)?$ ]] || energy_j="?"
  [[ "$avg_w" =~ ^[0-9]+(\.[0-9]+)?$ ]] || avg_w="?"

  echo -e "$1\t$2\t$CLASS\t$3\t$4\t$5\t${ver:-?}\t${npb_t:-?}\t${wall_t:-?}\t${mops:-?}\t$energy_j\t$avg_w\t$(basename "$7")" >> "$SUMMARY"

} #avg_w: potencia em watts e energy_j: energia gasta em joules 
#sum_e: energia total em joules
# NR == 2: guardar os primeiros valores de tempo e potencia como ponto de partida  e zera os acumuladores
#dt = $1 - prev_t: calcula quanto tempo se passou entre a leitura anterior e a leitura atual
#sum_e += ((prev_w + $5) / 2.0) * dt: média entre a potência anterior e a atual e multiplica pelo intervalo de tempo 
#(sum_e / sum_t): dividem energia o total de tempo e energia para obter media avg_w
#reaqd -r: captura os dois valores e salva em bash/summary.tsv

run() { # $1:project $2:bench $3:threads $4:rep $5:dir $6:binary
  local log=$OUT/$1/$2.$CLASS.t$3.r$4.log
  local log_watt=$OUT/$1/$2.$CLASS.t$3.r$4.watt.csv
  local tmp_log="$log.tmp"
  local tmp_watt="$log_watt.tmp"
  
  mkdir -p "$OUT/$1"

  # CHECKPOINT : Só pula se os dois arquivos finais existirem e não estiverem vazios
  if [ -s "$log" ] && [ -s "$log_watt" ]; then
    echo "[Pulando] $1 $2 threads=$3 rep=$4 (já concluído)"
    return
  fi

  # Remove restos de execuções interrompidas no meio por Ctrl+C
  rm -f "$tmp_log" "$tmp_watt"

  echo "$(date +%T) $1 $2 threads=$3 rep=$4"

  # 1. Inicia a leitura do wattímetro em background gravando no arquivo temporário
  #python3 "$ROOT/ler_watt.py" "$BT_PORT" "$tmp_watt" &
  #local watt_pid=$!
  sleep 1 # Aguarda estabilizar a leitura serial

  # 2. Executa o benchmark medindo o tempo
  (cd "$5" && OMP_NUM_THREADS=$3 RAY_NUM_THREADS=$3 /usr/bin/time -f 'elapsed_s=%e' "./$6" ) > "$tmp_log" 2>&1
  local exit_code=$?

  # 3. Encerra a gravação do wattímetro de forma limpa e aguarda fechar o arquivo
  #kill -TERM "$watt_pid" 2>/dev/null
  #wait "$watt_pid" 2>/dev/null

  # 4. Efetiva o checkpoint (move de .tmp para definitivo apenas se o benchmark não foi interrompido)
  if [ $exit_code -eq 0 ]; then
    mv "$tmp_log" "$log"
    touch "$log_watt"
    record "$1" "${2^^}" "$3" "$4" "$exit_code" "$log" "$log_watt"
  else
    echo "[Aviso] Execução interrompida ou falhou ($1 $2 t=$3 r=$4). Descartando temporários."
    rm -f "$tmp_log" "$tmp_watt"
    exit 1
  fi
}

# 1. Compilação dos binários C++ (SER e OMP)
for b in $BENCHES; do
  make -C "$SRC/NPB-CPP/NPB-SER" "$b" CLASS=$CLASS "CFLAGS=-O3" "CLINKFLAGS=-O3" > "$OUT/build.SER.$b.log" 2>&1
  make -C "$SRC/NPB-CPP/NPB-OMP" "$b" CLASS=$CLASS "CFLAGS=-O3 -fopenmp" "CLINKFLAGS=-O3 -fopenmp" > "$OUT/build.OMP.$b.log" 2>&1
done

# 2. Compilação dos binários Rust (RUST e RAYON)
for p in NPB-RUST NPB-RAYON; do
  (cd "$SRC/NPB-Rust/$p" && RUSTFLAGS="--cfg class=\"$CLASS\"" cargo build --release) > "$OUT/build.$p.log" 2>&1
done

# 3. Execução das repetições com suporte a pausa e retomada
for r in $(seq 1 $REPS); do
  for b in $BENCHES; do
    run NPB-SER   $b 1 $r "$SRC/NPB-CPP/NPB-SER/bin" $b.$CLASS
    run NPB-RUST  $b 1 $r "$SRC/NPB-Rust/NPB-RUST/target/release" $b
    for t in 1 2 3 4 5 6; do
      run NPB-OMP   $b $t $r "$SRC/NPB-CPP/NPB-OMP/bin" $b.$CLASS
      run NPB-RAYON $b $t $r "$SRC/NPB-Rust/NPB-RAYON/target/release" $b
    done
  done
done

echo "Fim de todos os testes! Resumo gerado em: $SUMMARY"