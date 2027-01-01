#!/usr/bin/env bash
# Tests sign.sh with keys that it makes for this and throws away. Needs a JDK and ANDROID_HOME with build-tools and a platform.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"

export TEST_PASSWORD=throwaway
for alias in upload app; do
  keytool -genkeypair -keystore keys.p12 -storepass:env TEST_PASSWORD -alias $alias -keyalg RSA -keysize 2048 -validity 9999 -dname CN=test 2>/dev/null
done
certificate() { keytool -list -v -keystore keys.p12 -storepass:env TEST_PASSWORD -alias "$1" | sed -n 's/^.*SHA256: *//p'; }
echo "STORE_PASSWORD=$TEST_PASSWORD" > right.env
echo "STORE_PASSWORD=wrong-one" > wrong.env
echo "STORE_PASSWORD=" > empty.env

mkdir base
echo test > base/a.txt
jar --create --no-manifest --file app.aab base
echo '<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="a.test"><uses-sdk android:minSdkVersion="30"/><application android:hasCode="false"/></manifest>' > AndroidManifest.xml
newest() { find "$ANDROID_HOME/$1" -mindepth 1 -maxdepth 1 -name "$2" | sort -V | tail -n 1; }
"$(newest build-tools '[0-9]*')/aapt2" link -o app.apk --manifest AndroidManifest.xml -I "$(newest platforms 'android-[0-9]*')/android.jar"

export KEYSTORE=keys.p12 PASSWORD_FILE=right.env UPLOAD_ALIAS=upload APP_ALIAS=app
UPLOAD_CERTIFICATE=$(certificate upload) APP_CERTIFICATE=$(certificate app)
export UPLOAD_CERTIFICATE APP_CERTIFICATE

failed=0
# expect WHAT RESULT COMMAND...: RESULT is "ok", or words of the error
expect() {
  local what=$1 result=$2 out
  shift 2
  if out=$("$@" 2>&1); then
    [ "$result" = ok ] && echo "ok: $what" && return
  elif [ "$result" != ok ] && [[ $out == *"$result"* ]]; then
    echo "ok: $what" && return
  fi
  echo "FAILED: $what: $out"
  failed=1
}
expect "signs both kinds" ok "$here/sign.sh" app.aab app.apk
[ -f app-signed.aab ] && [ -f app-signed.apk ] || { echo "FAILED: no signed files"; failed=1; }
cp app-signed.aab twice.aab
expect "refuses a signed bundle" "already signed" "$here/sign.sh" twice.aab
expect "refuses a wrong password" "does not open" env PASSWORD_FILE=wrong.env "$here/sign.sh" app.aab
expect "refuses an empty password" "no STORE_PASSWORD" env PASSWORD_FILE=empty.env "$here/sign.sh" app.aab
expect "refuses keys that are not revealed" "git secret reveal" env KEYSTORE=none.p12 "$here/sign.sh" app.aab
expect "refuses another key than Play knows" "not the expected one" env UPLOAD_CERTIFICATE="$APP_CERTIFICATE" "$here/sign.sh" app.aab
expect "refuses a fingerprint that is none" "not a SHA-256" env UPLOAD_CERTIFICATE=abc "$here/sign.sh" app.aab
expect "refuses an app without its key" "needed for an .apk" env -u APP_ALIAS "$here/sign.sh" app.apk
if [ -e twice-signed.aab ]; then echo "FAILED: a refused file was left behind"; failed=1; fi
exit $failed
