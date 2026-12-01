#!/usr/bin/env bash
# NPB classe A na borda: SER/OMP (C++) e RUST/RAYON (Rust), 1..6 threads, 10 repetições.
# Uso, na raiz do repositório (~/pp2026-2):  bash run_npb_borda.sh
ROOT=$(cd "$(dirname "$0")" && pwd)
SRC=$ROOT/src
OUT=$ROOT/classB
CLASS=B
REPS=10
BENCHES="is, ep, cg, mg, bt, ft, sp, lu"
SUMMARY=$OUT/summary.tsv
mkdir -p "$OUT"
[ -f "$SUMMARY" ] || echo -e "project\tbench\tclass\tthreads\trep\trun_exit\tverification\tnpb_time_s\ttime_s\tmops\ttcpu_pct\ttmem_kib" > "$SUMMARY"

record() { # project bench threads rep exit log
  local ver t m
  ver=$(grep -iE 'Verification *=' "$6" | head -1 | awk -F= '{gsub(/ /,"",$2);print $2}')
  t=$(grep -iE 'Time in seconds' "$6" | head -1 | awk -F= '{gsub(/ /,"",$2);print $2}')
  m=$(grep -iE 'Mop/s total' "$6" | head -1 | awk -F= '{gsub(/ /,"",$2);print $2}')
  #cpu=$(awk -F= '$1=="cpu"{print $2}' "$6") #Inicilizei CPU e MEM para os testes
  #mem=$(awk -F= '$1=="mem"{print $2}' "$6")
  cpu=$(grep -iE 'cpu=' "$6" | head -1 | awk -F= '{gsub(/ /,"",$2);print $2}')
  mem=$(grep -iE 'mem=' "$6" | head -1 | awk -F= '{gsub(/ /,"",$2);print $2}')
  echo -e "$1\t$2\t$CLASS\t$3\t$4\t$5\t${ver:-?}\t${t:-?}\t${m:-?}\t${cpu:-?}\t${mem:-?}" >> "$SUMMARY" #registrar CPU e MEM e salva em SUMMARY
}

run() { # project bench threads rep dir binary
  local log=$OUT/$1/$2.$CLASS.t$3.r$4.log
  mkdir -p "$OUT/$1"
  echo "$(date +%T) $1 $2 threads=$3 rep=$4"
(cd "$5" && OMP_NUM_THREADS=$3 RAY_NUM_THREADS=$3 /usr/bin/time -f 'elapsed_s=%e\ncpu= %P\nmem= %M' "./$6" ) > "$log" 2>&1 #Add coleta tempo de execução real, pico da MEM e Percentual de CPU utilizada
record "$1" "${2^^}" "$3" "$4" "$?" "$log"

}

# build (sem -mcmodel=medium do make.def: só existe em x86)
for b in $BENCHES; do
  make -C "$SRC/NPB-CPP/NPB-SER" "$b" CLASS=$CLASS "CFLAGS=-O3" "CLINKFLAGS=-O3" > "$OUT/build.SER.$b.log" 2>&1
  make -C "$SRC/NPB-CPP/NPB-OMP" "$b" CLASS=$CLASS "CFLAGS=-O3 -fopenmp" "CLINKFLAGS=-O3 -fopenmp" > "$OUT/build.OMP.$b.log" 2>&1
done
for p in NPB-RUST NPB-RAYON; do
  (cd "$SRC/NPB-Rust/$p" && RUSTFLAGS="--cfg class=\"$CLASS\"" cargo build --release) > "$OUT/build.$p.log" 2>&1
done

for r in $(seq 1 $REPS); do
  for b in $BENCHES; do
    run NPB-SER  $b 1 $r "$SRC/NPB-CPP/NPB-SER/bin" $b.$CLASS
    run NPB-RUST $b 1 $r "$SRC/NPB-Rust/NPB-RUST/target/release" $b
    for t in 1 2 3 4 5 6; do
      run NPB-OMP   $b $t $r "$SRC/NPB-CPP/NPB-OMP/bin" $b.$CLASS
      run NPB-RAYON $b $t $r "$SRC/NPB-Rust/NPB-RAYON/target/release" $b
    done
  done
done
echo "fim: $SUMMARY"
