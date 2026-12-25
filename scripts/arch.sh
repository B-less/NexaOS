# Which processor to build for; sourced by the build scripts, with $repo set.
#
#   (nothing)            x86_64: PCs. Output in build/, as always.
#   NEXA_ARCH=aarch64    phones (docs/MOBILE_PLAN.md). Output in build/aarch64/.
#
# Each processor has its own container images and output folder, so the two
# never mix. On a computer with the other processor the containers run
# through qemu-user (binfmt_misc): the same steps, only slower.
#
# Sets: alpine (3.24), base (the Alpine image), images (what the names of our
# own build images end with), out (the output folder, from the repository).
NEXA_ARCH=${NEXA_ARCH:-x86_64}
alpine=$(sed -n 's/^ALPINE_VERSION=//p' "$repo/build.conf")
alpine=${alpine%.*}
case $NEXA_ARCH in
    x86_64)
        base=alpine:$alpine images=$alpine out=build
        DOCKER_DEFAULT_PLATFORM=linux/amd64 ;;
    aarch64)
        base=arm64v8/alpine:$alpine images=$alpine-aarch64 out=build/aarch64
        DOCKER_DEFAULT_PLATFORM=linux/arm64 ;;
    *) echo "NEXA_ARCH is '$NEXA_ARCH': it can be x86_64 or aarch64" >&2; exit 1 ;;
esac
export NEXA_ARCH DOCKER_DEFAULT_PLATFORM
