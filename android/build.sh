#!/usr/bin/env bash
# Build the live P&L app (no Gradle, no libraries): android/build.sh OUT.apk
# Needs ANDROID_HOME (platforms/android-34, build-tools/36.0.0), a JDK 17+, and a signing key:
# KEYSTORE (PKCS12) with KEYSTORE_PASS in the environment. The key is never committed.
set -euo pipefail
cd "$(dirname "$0")"
out="${1:?usage: build.sh OUT.apk}"
bt="${ANDROID_HOME:?}/build-tools/36.0.0"
jar="$ANDROID_HOME/platforms/android-34/android.jar"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
"$bt/aapt2" compile --dir res -o "$tmp/res.zip"
"$bt/aapt2" link -o "$tmp/app.apk" -I "$jar" --manifest AndroidManifest.xml --java "$tmp/gen" \
  --min-sdk-version 26 --target-sdk-version 34 --version-code "${VERSION:-1}" \
  --version-name "${VERSION:-1}" "$tmp/res.zip"
mkdir -p "$tmp/classes" "$tmp/dex"
find src "$tmp/gen" -name '*.java' >"$tmp/files"
javac -nowarn --release 17 -cp "$jar" -d "$tmp/classes" @"$tmp/files"
find "$tmp/classes" -name '*.class' >"$tmp/classlist"
"$bt/d8" --release --min-api 26 --lib "$jar" --output "$tmp/dex" @"$tmp/classlist"
(cd "$tmp/dex" && zip -q -X "$tmp/app.apk" classes.dex)
"$bt/zipalign" -f 4 "$tmp/app.apk" "$tmp/aligned.apk"
"$bt/apksigner" sign --ks "${KEYSTORE:?}" --ks-type PKCS12 --ks-pass env:KEYSTORE_PASS \
  --v4-signing-enabled false \
  --out "$out" "$tmp/aligned.apk"
"$bt/apksigner" verify "$out"
