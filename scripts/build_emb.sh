#!/usr/bin/env bash
# Compila las APIs del EvoMaster Benchmark (WebFuzzing/Dataset) que usa el
# proyecto y deja cada .jar en apis/<api>/dist/. Solo necesita git y Docker:
# Maven y el JDK 8 corren dentro de un contenedor.
#
# Uso (desde la raíz del repositorio):  bash scripts/build_emb.sh
set -euo pipefail

TAG="v4.3.0"                                       # commit 915859080da033fc36feae54bab3ad4a7b04e872
MAVEN_IMAGE="maven:3.9.9-eclipse-temurin-8"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$HERE/apis/_emb_src"                          # ignorado por git

# api local | módulo Maven dentro de jdk_8_maven | jar que produce
APIS=(
  "features-service|cs/rest/original/features-service|features-service-sut.jar"
  "user-management|cs/rest/original/user-management|user-management-sut.jar"
)

if [ ! -d "$SRC/.git" ]; then
  git -c core.longpaths=true clone --quiet --depth 1 --branch "$TAG" --filter=blob:none --sparse \
    https://github.com/WebFuzzing/Dataset.git "$SRC"
  git -C "$SRC" config core.longpaths true
  git -C "$SRC" sparse-checkout set jdk_8_maven
fi
echo "EMB en $(git -C "$SRC" rev-parse HEAD)"

modules=""
for entry in "${APIS[@]}"; do
  IFS='|' read -r _ module _ <<< "$entry"
  modules="${modules:+$modules,}$module"
done

# El volumen de Maven conserva las dependencias descargadas entre compilaciones.
MSYS_NO_PATHCONV=1 docker run --rm \
  -v "$SRC/jdk_8_maven:/build" -v wdfs-m2:/root/.m2 -w /build \
  "$MAVEN_IMAGE" mvn -q -B -DskipTests -pl "$modules" -am package

for entry in "${APIS[@]}"; do
  IFS='|' read -r api module jar <<< "$entry"
  found="$(find "$SRC/jdk_8_maven/$module/target" -maxdepth 1 -name "$jar" | head -1)"
  [ -n "$found" ] || { echo "No se generó $jar" >&2; exit 1; }
  mkdir -p "$HERE/apis/$api/dist"
  cp "$found" "$HERE/apis/$api/dist/$jar"
  echo "$api: apis/$api/dist/$jar"
done
