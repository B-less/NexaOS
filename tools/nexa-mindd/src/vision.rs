//! "Where is the Save button?" A screenshot and a description in, a point
//! out, from the vision model (UGround) on its own llama-server.
//!
//! POST /v1/vision/ground {"image": base64, "mime": "image/jpeg", "target": "..."}
//!   -> {"x", "y"} from 0 to 1000 across and down the picture, "raw", "ms"
//!
//! Only nexa-screen (as the user) sends these; the picture stays on this
//! computer and is never written to disk.

use serde_json::{json, Value};

pub const MAX_TARGET: usize = 300;

/// The authors' grounding prompt (UGround-V1 model card), unchanged: the
/// model was trained on exactly this wording.
pub fn prompt(target: &str) -> String {
    format!("
  Your task is to help the user identify the precise coordinates (x, y) of a specific area/element/object on the screen based on a description.
  - Your response should aim to point to the center or a representative point within the described area/element/object as accurately as possible.
  - If the description is unclear or ambiguous, infer the most relevant area or element based on its likely context or purpose.
  - Your answer should be a single string (x, y) corresponding to the point of the interest.
  Description: {target}
  Answer:")
}

/// Checks the request and builds the model's (OpenAI-style) one.
pub fn request(body: &Value) -> Result<Value, String> {
    let target = body["target"].as_str().map(str::trim).unwrap_or("");
    if target.is_empty() || target.chars().count() > MAX_TARGET {
        return Err(format!("target must be 1 to {MAX_TARGET} characters"));
    }
    let mime = body["mime"].as_str().unwrap_or("image/jpeg");
    if !["image/jpeg", "image/png"].contains(&mime) {
        return Err("the picture must be JPEG or PNG".into());
    }
    let image = body["image"].as_str().unwrap_or("");
    if image.len() < 16 || !image.bytes().all(|b| b.is_ascii_alphanumeric() || b"+/=".contains(&b)) {
        return Err("image must be base64".into());
    }
    // Control characters in the description would break the prompt's shape.
    let target: String = target.chars().map(|c| if c.is_control() { ' ' } else { c }).collect();
    Ok(json!({
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": format!("data:{mime};base64,{image}")}},
            {"type": "text", "text": prompt(&target)},
        ]}],
        // The authors: "REMEMBER to set temperature to ZERO".
        "temperature": 0,
        "max_tokens": 24,
        // The same screenshot asked about again (the next button) reuses
        // the encoded picture: 0.7 s instead of 20+ s.
        "cache_prompt": true,
    }))
}

/// "(512, 288)" -> (512.0, 288.0). Also takes "[512, 288]" and "512,288".
pub fn parse_point(text: &str) -> Option<(f64, f64)> {
    let nums: Vec<f64> = text
        .split(|c: char| !(c.is_ascii_digit() || c == '.'))
        .filter(|s| !s.is_empty() && *s != ".")
        .filter_map(|s| s.parse().ok())
        .take(2)
        .collect();
    match nums[..] {
        [x, y] if (0.0..=1000.0).contains(&x) && (0.0..=1000.0).contains(&y) => Some((x, y)),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn points_from_the_models_words() {
        assert_eq!(parse_point("(903, 973)"), Some((903.0, 973.0)));
        assert_eq!(parse_point(" [12,5]"), Some((12.0, 5.0)));
        assert_eq!(parse_point("(500.5, 2)"), Some((500.5, 2.0)));
        assert_eq!(parse_point("(1200, 5)"), None, "off the picture");
        assert_eq!(parse_point("I can't see it"), None);
        assert_eq!(parse_point("(7)"), None);
    }

    #[test]
    fn requests_are_checked() {
        let ok = json!({"image": "aGVsbG8gd29ybGQgaGVsbG8=", "target": "the Save\nbutton"});
        let r = request(&ok).unwrap();
        assert_eq!(r["temperature"], 0);
        let parts = &r["messages"][0]["content"];
        assert!(parts[0]["image_url"]["url"].as_str().unwrap().starts_with("data:image/jpeg;base64,aGVs"));
        assert!(parts[1]["text"].as_str().unwrap().contains("Description: the Save button\n  Answer:"));
        assert!(request(&json!({"image": "aGVsbG8gd29ybGQgaGVsbG8=", "target": " "})).is_err());
        assert!(request(&json!({"image": "aGVsbG8gd29ybGQgaGVsbG8=", "target": "x".repeat(301)})).is_err());
        assert!(request(&json!({"image": "not base64 at all!!", "target": "x"})).is_err());
        assert!(request(&json!({"image": "aGVsbG8gd29ybGQgaGVsbG8=", "target": "x", "mime": "image/svg+xml"})).is_err());
    }
}
