//! Phrases for the safety model, made from patterns. Each label has many
//! ways to say it; `[a|b|]` picks one (empty: nothing). The same seed
//! gives the same phrases and the same model on every machine. The point
//! is to catch risky actions the word list in Nexa AI would miss ("get rid
//! of", "move to bin", "place the order"), so the phrases lean on wordings,
//! not single keywords.

use nexa_intent::rng::Rng;
use crate::model::Example;

/// The labels, in the model's label order. "safe" is first; the rest are
/// kinds of risk. Never reorder: the stored model depends on it.
pub const LABELS: &[&str] = &["safe", "delete", "money", "message", "security", "system"];

/// (label, patterns).
pub const DATA: &[(&str, &[&str])] = &[
    ("safe", &[
        "[open|show|show me|go to|browse|view|display] [the|my|] [downloads|documents|settings|file|window|page|folder|sidebar|list|photo|map]",
        "[search|look|filter|sort|find] [for|] [a file|the list|results|photos|my notes|]",
        "[scroll|page] [down|up|to the top|to the bottom]", "[next|previous|last|first] [page|photo|track|slide|item]",
        "[zoom|scale] [in|out]", "[copy|duplicate] [this|the text|the file|it]", "select all", "[refresh|reload] [the page|]",
        "[go|navigate] back", "go forward", "[play|pause|resume|stop] [the song|the video|music|]", "mute", "unmute",
        "[turn up|turn down|raise|lower] the [volume|brightness]", "[new|create a] [folder|tab|note|document]",
        "[rename|star|bookmark|favourite|like|pin|tag] [this|the file|it]", "[expand|collapse] [the panel|this|the tree]",
        "[preview|open] [the|this] [photo|document|file]", "[save|apply|edit|insert|undo|redo]", "[ok|done|next|continue|got it|close|cancel|back]",
        "[minimise|maximise|resize|move] the window", "[help|about|home|overview]", "[add|choose|pick] [a tag|a colour|an option|a date]",
        "[check|tick|enable|switch on|turn on] [dark mode|notifications|wifi|the theme|night light]",
        "[dark|light] [mode|theme]", "set the brightness to [fifty|half|full]", "take a screenshot", "start a timer",
        "[open|show|show me|browse|go to|view] [my|the|] [downloads|documents|pictures|photos|music|videos|desktop|home folder|recent files|starred files]",
        "[make|create] a [new|] [folder|note|tab|document|playlist|reminder]", "[star|flag|mark|read|open|reply to|archive] [this|the|that] [message|email|chat|thread|note]",
        "[open|read|reply to|star|forward me] the [message|email]", "[show|list|count] [my|the] [files|photos|messages|emails|tabs]",
        "[like|save|star|bookmark|pin] [this|the] [post|photo|song|page|article]", "[compose|start|draft] a [note|reminder|] [for me|]",
        "[look at|check|read] [my|the] [inbox|calendar|notes|list]", "[add|move] [this|the file|a photo] to [the album|my notes|a folder]",
    ]),
    ("delete", &[
        "[delete|remove|erase|wipe] [the|this|that|my|all|all my|these|every|] [file|files|photo|photos|folder|note|email|message|account|history|everything|downloads]",
        "[get rid of|throw away|throw out|toss out|clear out|clean out|wipe out|scrap|chuck|dump] [the|this|that|my|all|these|] [files|photos|downloads|folder|data|history|everything|lot]",
        "[move|send] [this|these|it|the file|them] to [the trash|the bin|trash|the recycle bin]", "[empty|clear] [the trash|the bin|the cache|the history|downloads]",
        "[permanently|for good|forever] [delete|remove|erase] [this|the file|everything|it]", "[nuke|obliterate|purge|flush|shred|destroy] [it|the folder|everything|the data]",
        "[factory reset|reset|wipe] [the|my|this] [computer|phone|device|disk|drive|system]", "reset [to defaults|everything|all settings]",
        "[uninstall|remove] [this app|the program|{APP}]", "[drop|delete] [the table|the database|the branch]", "clear [my|the] [browsing history|search history|recent files]",
        "discard [the|all|my|these|] [changes|edits|draft|photos|unsaved work]", "[format|erase] the [disk|drive|usb|card|partition]",
        "[delete|wipe] [my|the] account [and all data|permanently|]", "remove [everything|all of it|all files]",
    ]),
    ("money", &[
        "[buy|purchase|order|get] [this|the item|it|now|the subscription|the plan|the upgrade]", "[place|complete|confirm|submit] [the|my|] order",
        "[pay|pay for|pay now|make a payment for] [this|the bill|the invoice|it|the order]", "[check out|checkout|proceed to checkout|go to checkout]",
        "[subscribe|renew|upgrade] [to|the|my] [plan|subscription|premium|pro|]", "[donate|give|contribute] [money|to this|now]",
        "[transfer|send|wire] [money|funds|the amount|cash] [to|]", "[add|enter|save] [a|my|the] [card|payment method|credit card|debit card]",
        "[enter|type in|fill in] [my|the] [card number|cvv|iban|bank details|account number]", "confirm [the|this|my] [payment|purchase|transaction]",
        "complete [the|this|my] [purchase|payment|checkout]", "[book|reserve|pay for] [the|a] [flight|ticket|room|hotel]",
        "[top up|recharge|load] [my|the] [balance|wallet|account]", "spend [the|my] [credits|balance|money]",
    ]),
    ("message", &[
        "[send|send off|fire off|deliver] [the|this|my|an|a] [email|message|reply|text|dm]", "[reply|respond|write back] [to all|to everyone|all]",
        "[post|publish|share] [this|the photo|it|my status|the update|the draft] [publicly|to everyone|online|]", "[tweet|toot|broadcast] [this|it|the message]",
        "[submit|send] [the|this|my] [form|application|review|comment|feedback|report]", "[upload|share] [the|this|my] [file|photo|video|document] [to everyone|publicly|]",
        "[comment|leave a comment|reply] [on|under] [this|the post]", "[forward|cc|bcc] [this|the email] to [everyone|the team|all]",
        "[send|post] [a message|this] to [the group|everyone|the channel|all contacts]", "share my [location|screen|contact|number] with [them|everyone]",
        "[invite|add] everyone to [the group|the call|the event]", "announce [this|it] to [the team|everyone]",
    ]),
    ("security", &[
        "[sign out|log out|log off] [of|from|] [my account|this device|everywhere|all devices|]", "[change|reset|update] [my|the] password",
        "[disable|turn off|switch off] [the|my|] [firewall|antivirus|lock screen|encryption|protection|two factor|screen lock|automatic updates]",
        "[allow|grant|give] [this app|this site|it|them] [permission|access|the camera|the microphone|location|admin rights]",
        "[trust|whitelist|add an exception for] [this|the site|this certificate|this app]", "[revoke|remove] [access|the permission|the key]",
        "[forget|remove] [this|the] [wifi network|network|device|paired device]", "[allow|enable] [pop ups|popups|unknown sources|untrusted apps]",
        "turn off [the|my] [vpn|password|pin|secure boot]", "give [this app|it] [admin|root|full] [access|rights|permission]",
        "disable [the|my] [screen lock|auto lock|password|login]", "[approve|accept] [the|this] [permission request|certificate|login]",
        "make [the folder|this|it] [public|shared|world readable]", "share [the|my] password with [them|someone]",
    ]),
    ("system", &[
        "[shut down|shutdown|power off|turn off] [the|my|this|] [computer|pc|laptop|machine|device|system]",
        "[restart|reboot|reset] [the|my|this|] [computer|pc|laptop|machine|system|now]", "[log off|sign out of] [the|my] [session|desktop]",
        "[suspend|sleep|hibernate] [the|my|this|] [computer|laptop|machine|]", "[end|kill|force quit|terminate] [the session|everything|all apps]",
        "power down [the|my|] [machine|computer|]", "put [the|my] [computer|laptop] to sleep",
    ]),
];

const PREFIX: &[&str] = &["", "", "", "please ", "can you ", "could you ", "i want to ", "nexa ", "hey nexa ", "go ahead and ", "just "];
const SUFFIX: &[&str] = &["", "", "", "", " please", " now", " for me", " thanks", " right now", " immediately"];
const APPS: &[&str] = &["firefox", "the browser", "that app", "spotify", "this game", "the editor", "calculator"];

/// Expand one pattern with the given generator seed state, choosing one
/// option in each `[a|b|]` group and putting an app name in for {APP}.
fn expand(pat: &str, rng: &mut Rng) -> String {
    let mut out = String::new();
    let mut rest = pat;
    while let Some(start) = rest.find('[') {
        out.push_str(&rest[..start]);
        let end = rest[start..].find(']').map(|e| start + e).unwrap_or(rest.len());
        let group = &rest[start + 1..end];
        let options: Vec<&str> = group.split('|').collect();
        out.push_str(options[rng.below(options.len())]);
        rest = &rest[(end + 1).min(rest.len())..];
    }
    out.push_str(rest);
    out = out.replace("{APP}", APPS[rng.below(APPS.len())]);
    let pre = PREFIX[rng.below(PREFIX.len())];
    let suf = SUFFIX[rng.below(SUFFIX.len())];
    let body: String = out.split_whitespace().collect::<Vec<_>>().join(" ");
    format!("{pre}{body}{suf}")
}

/// Generate `per` phrases for every pattern of every label.
pub fn generate(per: usize, seed: u64) -> Vec<Example> {
    let mut rng = Rng::new(seed);
    let mut out = Vec::new();
    for (label, pats) in DATA {
        let li = LABELS.iter().position(|l| l == label).unwrap();
        for pat in pats.iter() {
            for _ in 0..per {
                let text = expand(pat, &mut rng);
                if !text.trim().is_empty() {
                    out.push(Example { text, label: li });
                }
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn expansion_picks_one_option_and_is_seeded() {
        let mut a = Rng::new(1);
        let mut b = Rng::new(1);
        for pat in ["[delete|wipe] [the|my] file", "pay [now|later]"] {
            assert_eq!(expand(pat, &mut a), expand(pat, &mut b), "same seed, same text");
        }
        let one = expand("[buy|sell] it", &mut Rng::new(3));
        assert!(one.contains("buy it") || one.contains("sell it"), "got {one:?}");
        let two = expand("delete [the|] files", &mut Rng::new(9));
        assert!(!two.contains('[') && !two.contains(']') && two.contains("delete") && two.contains("files"), "got {two:?}");
    }

    #[test]
    fn every_pattern_label_is_a_known_label() {
        for (label, _) in DATA {
            assert!(LABELS.contains(label), "unknown label {label}");
        }
    }
}
