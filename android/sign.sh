#!/usr/bin/env bash
# Signs Android files and checks the result. usage: sign.sh FILE.aab|FILE.apk ...
# Writes FILE-signed.aab or FILE-signed.apk beside each. Needs a JDK, and for an .apk ANDROID_HOME with build-tools.
#
# Settings, from the environment:
#   KEYSTORE       the keystore, revealed
#   PASSWORD_FILE  a file with the line STORE_PASSWORD=...
#   UPLOAD_ALIAS   the key for .aab files, and UPLOAD_CERTIFICATE its certificate's SHA-256, as Play Console shows it
#   APP_ALIAS      the key for .apk files, and APP_CERTIFICATE its certificate's SHA-256. Not needed without .apk files
set -euo pipefail

die() { echo "sign.sh: $*" >&2; exit 1; }
# a SHA-256 in lower case without colons
plain() { tr -d ': ' | tr 'A-F' 'a-f'; }
# the SHA-256 of each certificate in keytool's output
digests() { sed -n 's/^.*SHA256: *//p' | plain | sort -u; }

[ $# -gt 0 ] || die "usage: sign.sh FILE.aab|FILE.apk ..."
[ -s "${KEYSTORE:?}" ] && [ -s "${PASSWORD_FILE:?}" ] || die "the keys are not there. Run: git secret reveal"
STORE_PASSWORD=$(sed -n 's/^STORE_PASSWORD=//p' "$PASSWORD_FILE")
[ -n "$STORE_PASSWORD" ] || die "no STORE_PASSWORD in $PASSWORD_FILE"
export STORE_PASSWORD # the tools read it from the environment, so it is in no command's arguments

for file in "$@"; do
  [ -f "$file" ] || die "no such file: $file"
  case $file in
    *.aab) kind=aab alias=${UPLOAD_ALIAS:?} want=${UPLOAD_CERTIFICATE:?} ;;
    *.apk) kind=apk alias=${APP_ALIAS:?needed for an .apk} want=${APP_CERTIFICATE:?needed for an .apk} ;;
    *) die "neither .aab nor .apk: $file" ;;
  esac
  want=$(plain <<<"$want")
  [[ $want =~ ^[0-9a-f]{64}$ ]] || die "not a SHA-256: $want"
  have=$(keytool -list -v -keystore "$KEYSTORE" -storepass:env STORE_PASSWORD -alias "$alias" | digests) || have=
  [ "$have" = "$want" ] || die "the keystore does not open, or its key $alias is not the expected one"

  signed=${file%.*}-signed.$kind
  rm -f "$signed"
  trap 'rm -f "$signed"' EXIT # a failed run leaves nothing behind
  if [ $kind = aab ]; then
    # a second signature would be added to the first, not replace it
    entries=$(unzip -Z1 "$file")
    if grep -qiE '^META-INF/[^/]+\.(SF|RSA|DSA|EC)$' <<<"$entries"; then die "already signed: $file"; fi
    jarsigner -keystore "$KEYSTORE" -storepass:env STORE_PASSWORD -sigalg SHA256withRSA -digestalg SHA-256 -signedjar "$signed" "$file" "$alias" >/dev/null
    # -strict: without it, jarsigner also passes a file that is signed only in part
    jarsigner -verify -strict -keystore "$KEYSTORE" -storepass:env STORE_PASSWORD "$signed" "$alias" >/dev/null || die "the signature does not verify: $signed"
    got=$(keytool -printcert -jarfile "$signed" | digests)
  else
    # the newest build-tools that are no preview
    apksigner=$(find "${ANDROID_HOME:?set it to the Android SDK}/build-tools/" -mindepth 2 -maxdepth 2 -name apksigner | grep -E '/[0-9]+(\.[0-9]+)*/apksigner$' | sort -V | tail -n 1) || die "no build-tools in $ANDROID_HOME"
    "$apksigner" sign --ks "$KEYSTORE" --ks-key-alias "$alias" --ks-pass env:STORE_PASSWORD --v4-signing-enabled false --out "$signed" "$file"
    got=$("$apksigner" verify --print-certs "$signed" | sed -n 's/^.*certificate SHA-256 digest: *//p' | sort -u)
  fi
  [ "$got" = "$want" ] || die "signed by another key than $alias: $signed"
  trap - EXIT
  echo "$signed"
  echo "  $alias, certificate SHA-256 $want"
done
