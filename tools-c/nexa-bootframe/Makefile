# nexa-bootframe: built by scripts/build-c-tools.sh in the nexa-rust-apps image.
# The protocol code is generated outside the source tree.
LAYER = /usr/share/wlr-protocols/unstable/wlr-layer-shell-unstable-v1.xml
XDG = $(shell pkg-config --variable=pkgdatadir wayland-protocols)/stable/xdg-shell/xdg-shell.xml
GEN ?= /tmp/nexa-bootframe-gen
CFLAGS ?= -O2 -g0
CFLAGS += -std=gnu11 -Wall -Wextra -Wno-unused-parameter -D_FORTIFY_SOURCE=2 -fstack-protector-strong -fPIE -I$(GEN)
LDFLAGS += -pie -Wl,-z,relro,-z,now

nexa-bootframe: nexa-bootframe.c ../../bootsplash.c ../../bootsplash-phone.h ../nexa-hive/scene.h
	mkdir -p $(GEN)
	wayland-scanner client-header $(LAYER) $(GEN)/layer-shell.h
	wayland-scanner private-code $(LAYER) $(GEN)/layer-shell.c
	wayland-scanner private-code $(XDG) $(GEN)/xdg-shell.c
	$(CC) $(CFLAGS) -o $@ nexa-bootframe.c $(GEN)/layer-shell.c $(GEN)/xdg-shell.c $(LDFLAGS) -lwayland-client -lm

clean:
	rm -f nexa-bootframe
