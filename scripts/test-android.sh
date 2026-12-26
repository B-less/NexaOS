#!/bin/sh
# nexa-android: its unit tests, and a whole download from a small server on
# this computer: cut off, paused, continued, checked, removed, and refused
# when it isn't what the list describes. Real Android isn't fetched.
set -eu
repo=$(cd "$(dirname "$0")/.." && pwd)
version=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
docker run --rm -v "$repo:/src" -v /var/tmp/nexa-cargo:/root/.cargo/registry -e CARGO_TARGET_DIR=/src/tools/target -e NEXA_ANDROID_E2E=1 \
    -e OWNER="$(id -u):$(id -g)" -w /src/tools "nexa-rust:${version%.*}" sh -c '
command -v curl >/dev/null || apk add -q curl
printf "#!/bin/sh\nexit 3\n" > /usr/local/bin/rc-service; chmod +x /usr/local/bin/rc-service
rc=0; cargo test -q -p nexa-android 2>&1 || rc=$?
chown -R "$OWNER" target Cargo.lock; exit $rc'
