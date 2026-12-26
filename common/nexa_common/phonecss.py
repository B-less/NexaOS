"""The stylesheet of NexaOS's apps on a phone. phone.py has the rest of
their look; this is by itself because the session also keeps it as a file
(themes.py) for apps that aren't in Python (nexalang/src/phone_ui.h)."""


def css(gtk4=False):
    """One level above every app's own stylesheet (titlebar.py)."""
    drop = "" if gtk4 else "-gtk-icon-shadow: none;"
    return f"""
window.background {{ background-image: none; background-color: @nexa_bg_deep; }}
dialog.background {{ background-image: none; background-color: @nexa_bg_deep; }}
dialog.background > box {{ background-color: transparent; }}
{"window.background.csd, dialog.background.csd { box-shadow: none; border-radius: 0; }" if gtk4 else
 "window.background > decoration, dialog.background > decoration { box-shadow: none; border: none; border-radius: 0; margin: 0; }"}
window.background *:focus, window.background *:focus-visible {{ outline: none; }}
headerbar.nexa-titlebar {{ background-image: none; background-color: @nexa_bg_deep; border: none; box-shadow: none;
    min-height: 56px; padding: 4px 14px 0 18px; border-radius: 0; }}
.nexa-phone-title {{ font-family: "Inter Display", "Inter", sans-serif; font-weight: 800; font-size: 30px; letter-spacing: -0.7px;
    color: @nexa_text_strong; }}
.nexa-phone-title.small {{ font-size: 19px; font-weight: 700; letter-spacing: -0.2px; }}
#pagetitle, #page-title {{ font-size: 22px; font-weight: 800; }}
#fieldlabel, #status, #error, #sidehead, #panel-muted, .nexa-caption {{ font-size: 13px; }}

/* A finger points at nothing: what a pointer would be told only covers things. */
tooltip, tooltip * {{ opacity: 0; }}

/* Buttons: pills, as tall as a finger */
button {{ min-height: 42px; min-width: 24px; padding: 0 17px; border-radius: 999px; border: none; box-shadow: none;
    background-image: none; background-color: alpha(@nexa_text_strong, 0.11); color: @nexa_text_strong; text-shadow: none; {drop} }}
button:hover {{ background-color: alpha(@nexa_text_strong, 0.15); }}
button:active, button:checked {{ background-color: @nexa_text_strong; color: @nexa_bg_deep; box-shadow: none; }}
button:active label, button:checked label {{ color: @nexa_bg_deep; }}
button:disabled {{ background-color: alpha(@nexa_text_strong, 0.05); color: alpha(@nexa_text_strong, 0.34); }}
button:disabled label {{ color: alpha(@nexa_text_strong, 0.34); }}
button.suggested-action, #actionbtn, #primary, #send {{ background-color: @nexa_accent; color: @nexa_on_accent; font-weight: 700; }}
button.suggested-action label, #actionbtn label, #primary label, #send label {{ color: @nexa_on_accent; font-weight: 700; }}
button.nx-btn {{ border-radius: 999px; border: none; padding: 0 17px; }}
#hexplay {{ padding: 0; background-color: transparent; }}
button.destructive-action {{ background-color: @nexa_crit; color: @nexa_on_accent; }}
button.suggested-action:disabled, #actionbtn:disabled, #primary:disabled {{ background-color: alpha(@nexa_text_strong, 0.05); }}
button.suggested-action:disabled label {{ color: alpha(@nexa_text_strong, 0.34); }}
spinbutton button, notebook tab button, treeview button {{ min-height: 0; border-radius: 0; background-color: transparent; }}
spinbutton button {{ min-width: 30px; padding: 0 6px; }}
notebook tab button {{ padding: 0 4px; }}
combobox button, dropdown > button {{ border-radius: 16px; }}
headerbar.nexa-titlebar button.nexa-hexbtn {{ padding: 0; min-width: 42px; }}
button.nexa-phone-back {{ padding: 0; min-width: 40px; min-height: 40px; background-color: transparent; color: @nexa_accent; }}
button.nexa-phone-back label {{ color: @nexa_accent; }}

.nexa-phone-tight {{ padding: 10px; }}
.nexa-phone-tight button {{ padding: 0 6px; }}
#themecard, #layercard {{ border-radius: 24px; padding: 8px; }}
button.lf-cell {{ background-color: transparent; border-radius: 24px; padding: 0; }}
.lf-panel {{ background-color: transparent; border: none; }}

/* A row of pills */
.nexa-phone-strip {{ background-color: transparent; background-image: none; border: none; }}
.nexa-phone-strip > * {{ background-color: transparent; background-image: none; border: none; }}
.nexa-phone-bottom {{ background-color: @nexa_bg_deep; border-radius: 0; box-shadow: inset 0 1px alpha(@nexa_text_strong, 0.10); }}
button.nexa-phone-tab {{ background-color: transparent; padding: 0 15px; }}
button.nexa-phone-tab label {{ color: @nexa_muted; font-weight: 600; font-size: 15px; }}
button.nexa-phone-tab:checked {{ background-color: @nexa_text_strong; }}
button.nexa-phone-tab:checked label {{ color: @nexa_bg_deep; }}
#toolbar, #findbar, #statusbar, #statusrow, #store-top, #header {{ background-color: transparent; background-image: none; border: none; box-shadow: none; }}

/* Rows in one card: cells() says which are its ends */
.nexa-cell {{ min-height: 40px; padding: 7px 14px 7px 16px; border-radius: 0; background-color: alpha(@nexa_text_strong, 0.08);
    background-image: linear-gradient(to right, transparent 16px, alpha(@nexa_text_strong, 0.12) 16px); background-size: 100% 1px;
    background-position: 0 100%; background-repeat: no-repeat; }}
.nexa-cell.first {{ border-top-left-radius: 22px; border-top-right-radius: 22px; }}
.nexa-cell.last {{ border-bottom-left-radius: 22px; border-bottom-right-radius: 22px; background-image: none; }}
button.nexa-cell {{ min-height: 40px; color: @nexa_text_strong; }}
button.nexa-cell label {{ font-size: 16px; }}
button.nexa-cell.sign {{ background-image: linear-gradient(to right, transparent 64px, alpha(@nexa_text_strong, 0.12) 64px); }}
button.nexa-cell.sign.last {{ background-image: none; }}
button.nexa-cell:hover {{ background-color: alpha(@nexa_text_strong, 0.10); }}
button.nexa-cell:active {{ background-color: alpha(@nexa_text_strong, 0.20); color: @nexa_text_strong; }}
button.nexa-cell:active label {{ color: @nexa_text_strong; }}

/* Lists: every row a finger tall */
list, list > row, #sidebar, #nav {{ background-color: transparent; background-image: none; }}
list > row {{ min-height: 48px; border-radius: 16px; border: none; padding: 2px 8px; }}
list > row:selected {{ background-color: alpha(@nexa_text_strong, 0.12); color: @nexa_text_strong; }}
treeview.view {{ min-height: 44px; font-size: 14.5px; }}
#menuitem {{ min-height: 52px; border-radius: 18px; padding: 0 16px; background-color: alpha(@nexa_text_strong, 0.07);
    color: @nexa_text_strong; }}
menu menuitem, .menu menuitem {{ min-height: 40px; padding: 2px 16px; }}
menu, .menu, popover.background, popover > contents {{ border-radius: 20px; }}

/* Fields */
entry {{ min-height: 42px; border-radius: 14px; padding: 0 14px; border: none; background-color: alpha(@nexa_text_strong, 0.10); font-size: 15px; }}
entry:focus{", entry:focus-within" if gtk4 else ""} {{ outline: none; box-shadow: inset 0 0 0 2px @nexa_accent; }}
spinbutton, spinbutton entry {{ min-height: 42px; border-radius: 16px; }}
scale {{ min-height: 40px; }}
scale trough {{ min-height: 8px; }}
scale slider {{ min-width: 26px; min-height: 26px; margin: -9px; }}
switch {{ min-width: 26px; min-height: 28px; }}
switch slider {{ min-width: 24px; min-height: 24px; }}
check, radio {{ min-width: 22px; min-height: 22px; }}
notebook > header {{ background-color: transparent; background-image: none; }}
notebook > header.top > tabs {{ background-color: transparent; padding: 0; }}
notebook > header tab {{ min-height: 40px; padding: 0 16px; border-radius: 999px; font-size: 15px; }}
notebook > header tab:checked {{ background-color: @nexa_text_strong; box-shadow: none; }}
notebook > header tab:checked label {{ color: @nexa_bg_deep; }}
notebook > stack:not(:only-child) {{ background-color: transparent; border: none; }}

/* The Calculator: the number is the page */
#display {{ font-family: "Inter Display", "Inter", sans-serif; font-size: 54px; font-weight: 300; background-color: transparent; }}
#opdisplay {{ font-size: 17px; background-color: transparent; }}
#calcbtn, #calcbtn label {{ font-size: 24px; font-weight: 500; }}
#clearbtn label {{ font-size: 19px; color: @nexa_crit; }}
#opbtn label {{ font-size: 25px; color: @nexa_accent; }}
button.nexa-hex, button.nexa-hex:hover, button.nexa-hex:active {{ background-color: transparent; background-image: none; border: none; box-shadow: none; min-width: 0; min-height: 0; padding: 0; }}
#eqbtn label {{ font-size: 25px; color: @nexa_on_accent; }}
"""


def base_css():
    """Below the apps' stylesheets: sizes they may change."""
    return "label { font-size: 14.5px; }\n"
