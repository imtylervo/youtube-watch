//! Recognized words to `MM:SS  text` lines (`HH:MM:SS` when the audio passes 1 h).

use std::fmt::Write as _;

use tinyasr::Word;

/// A line past this length ends at the next comma.
const SOFT_SECONDS: f32 = 8.0;
/// A line never passes this length.
const HARD_SECONDS: f32 = 15.0;

pub struct Transcript {
    long: bool,
    text: String,
    line: String,
    start: f32,
}

fn stamp(seconds: f32, long: bool) -> String {
    #[expect(
        clippy::cast_possible_truncation,
        clippy::cast_sign_loss,
        reason = "audio times are small and positive"
    )]
    let s = seconds.max(0.0) as u32;
    let (h, m, s) = (s / 3600, s % 3600 / 60, s % 60);
    if long {
        format!("{h:02}:{m:02}:{s:02}")
    } else {
        format!("{m:02}:{s:02}")
    }
}

impl Transcript {
    pub fn new(long: bool) -> Self {
        Self {
            long,
            text: String::new(),
            line: String::new(),
            start: 0.0,
        }
    }

    /// Adds the words of one piece; a piece ends its line.
    pub fn add(&mut self, words: &[Word]) {
        for word in words {
            let text = word.text.trim();
            if text.is_empty() {
                continue;
            }
            if self.line.is_empty() {
                self.start = word.start;
            } else if !word.join {
                self.line.push(' ');
            }
            self.line.push_str(text);
            let seconds = word.end - self.start;
            let sentence = text.ends_with(['.', '?', '!', '…', '。', '？', '！', '။', '។', '।']);
            let clause = text.ends_with([',', ';', ':', '，', '、']);
            if sentence || (clause && seconds >= SOFT_SECONDS) || seconds >= HARD_SECONDS {
                self.end_line();
            }
        }
        self.end_line();
    }

    fn end_line(&mut self) {
        if !self.line.is_empty() {
            let stamp = stamp(self.start, self.long);
            let _ = writeln!(self.text, "{stamp}  {}", self.line); // writing to a String cannot fail
            self.line.clear();
        }
    }

    pub fn finish(mut self) -> String {
        self.end_line();
        self.text
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn word(text: &str, start: f32, end: f32) -> Word {
        Word {
            text: text.into(),
            start,
            end,
            join: false,
        }
    }

    #[test]
    fn a_sentence_is_a_line_with_its_start_time() {
        let mut t = Transcript::new(false);
        t.add(&[
            word("Xin", 61.2, 61.4),
            word("chào.", 61.4, 61.9),
            word("Dùng", 65.0, 65.3),
            word("Docker", 65.3, 66.0),
        ]);
        assert_eq!(t.finish(), "01:01  Xin chào.\n01:05  Dùng Docker\n");
    }

    #[test]
    fn long_audio_has_hours() {
        let mut t = Transcript::new(true);
        t.add(&[word("Hi.", 3661.0, 3662.0)]);
        assert_eq!(t.finish(), "01:01:01  Hi.\n");
    }

    #[test]
    fn a_long_sentence_is_split_at_a_comma_or_at_the_limit() {
        let mut t = Transcript::new(false);
        t.add(&[
            word("a,", 0.0, 2.0),
            word("b,", 2.0, 9.0),
            word("c", 9.0, 20.0),
            word("d", 20.0, 25.0),
            word("e", 25.0, 26.0),
        ]);
        assert_eq!(t.finish(), "00:00  a, b,\n00:09  c d\n00:25  e\n");
    }

    #[test]
    fn joined_words_have_no_space() {
        let mut t = Transcript::new(false);
        t.add(&[
            word("你", 0.0, 0.2),
            Word {
                join: true,
                ..word("好。", 0.2, 0.4)
            },
        ]);
        assert_eq!(t.finish(), "00:00  你好。\n");
    }

    #[test]
    fn no_words_give_no_lines() {
        let mut t = Transcript::new(false);
        t.add(&[]);
        assert_eq!(t.finish(), "");
    }
}
