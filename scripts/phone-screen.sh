# Sourced inside a test container (/src is the repository) that shows an app
# from apps/ on a phone: the phone's screen and settings as nexa-desktop makes
# them (scripts/generate-configs.sh, screen_conf), nexa-hive for the swipe
# back, and the on-screen keyboard. Writes /tmp/sway.conf; needs /tmp/bin.
apk info -e wtype wvkbd | grep -q wvkbd || apk add --no-cache -q wtype wvkbd >/dev/null
export NEXA_PHONE=1 GTK_IM_MODULE=wayland
mkdir -p /usr/share/icons /desktop
cp -r /src/assets/iconset/NexaHexa /usr/share/icons/
cp /src/build/test/nexa-hive /tmp/bin/
PYTHONPATH=/src/common python3 -m nexa_common.themes apply --saved --no-reload >/dev/null
cat > /tmp/sway.conf <<'CONF'
output * resolution 720x1440 scale 2 bg #000000 solid_color
seat * xcursor_theme Adwaita 24
workspace_layout tabbed
hide_edge_borders --i3 none
default_border none
default_floating_border none
font pango:monospace 1px
titlebar_padding 1 1
titlebar_border_thickness 0
client.focused #170c29 #170c29 #170c29 #170c29 #170c29
client.focused_inactive #170c29 #170c29 #170c29 #170c29 #170c29
client.unfocused #170c29 #170c29 #170c29 #170c29 #170c29
CONF
