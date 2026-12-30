//! 16 kHz mono 16-bit WAV files.

use std::fs;
use std::path::Path;

use anyhow::{Context, Result, bail};

const SAMPLE_RATE: usize = tinyasr::SAMPLE_RATE as usize;
const BYTES_PER_SECOND: usize = SAMPLE_RATE * 2;

pub struct Wav {
    file: Vec<u8>,
    samples: std::ops::Range<usize>,
}

fn u16_at(bytes: &[u8], at: usize) -> Option<u16> {
    Some(u16::from_le_bytes(*bytes.get(at..)?.first_chunk()?))
}

fn u32_at(bytes: &[u8], at: usize) -> Option<u32> {
    Some(u32::from_le_bytes(*bytes.get(at..)?.first_chunk()?))
}

impl Wav {
    pub fn read(path: &Path) -> Result<Self> {
        let file = fs::read(path).with_context(|| format!("failed to read {}", path.display()))?;
        Self::parse(file).with_context(|| format!("{}", path.display()))
    }

    fn parse(file: Vec<u8>) -> Result<Self> {
        if file.get(..4) != Some(b"RIFF") || file.get(8..12) != Some(b"WAVE") {
            bail!("not a WAV file");
        }
        let mut at = 12;
        let mut format_ok = false;
        while let (Some(id), Some(size)) = (file.get(at..at + 4), u32_at(&file, at + 4)) {
            let body = at + 8;
            let end = body.saturating_add(usize::try_from(size)?);
            if id == b"fmt " {
                let channels = u16_at(&file, body + 2);
                let rate = u32_at(&file, body + 4);
                let bits = u16_at(&file, body + 14);
                format_ok = (channels, rate, bits) == (Some(1), Some(tinyasr::SAMPLE_RATE), Some(16));
            } else if id == b"data" {
                if !format_ok {
                    break;
                }
                // ffmpeg leaves a too large size when it could not seek back: stop at the end of the file
                let samples = body..end.min(file.len());
                return Ok(Self { file, samples });
            }
            at = end + (end & 1); // chunks are padded to an even size
        }
        bail!("expected 16 kHz mono 16-bit audio")
    }

    fn data(&self) -> &[u8] {
        self.file.get(self.samples.clone()).unwrap_or_default()
    }

    pub fn seconds(&self) -> usize {
        self.data().len() / BYTES_PER_SECOND
    }

    /// The samples in [-1, 1], `seconds` of audio at a time.
    pub fn chunks(&self, seconds: usize) -> impl Iterator<Item = Vec<f32>> {
        self.data().chunks(seconds * BYTES_PER_SECOND).map(|chunk| {
            let (samples, _) = chunk.as_chunks::<2>();
            samples
                .iter()
                .map(|&s| f32::from(i16::from_le_bytes(s)) / 32768.0)
                .collect()
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn wav(channels: u16, rate: u32, extra: &[u8], samples: &[i16]) -> Vec<u8> {
        let mut b = b"RIFF\0\0\0\0WAVEfmt \x10\0\0\0\x01\0".to_vec();
        b.extend(channels.to_le_bytes());
        b.extend(rate.to_le_bytes());
        b.extend([0; 6]);
        b.extend(16u16.to_le_bytes());
        b.extend(extra);
        b.extend(b"data");
        b.extend(u32::MAX.to_le_bytes()); // unknown size, as ffmpeg writes to a pipe
        b.extend(samples.iter().flat_map(|s| s.to_le_bytes()));
        b
    }

    #[test]
    fn samples_are_read_after_other_chunks() -> Result<()> {
        let parsed = Wav::parse(wav(1, 16000, b"LIST\x03\0\0\0abc\0", &[0, 16384, -32768]))?;
        assert_eq!(parsed.chunks(1).collect::<Vec<_>>(), [[0.0, 0.5, -1.0]]);
        Ok(())
    }

    #[test]
    fn long_audio_comes_in_chunks() -> Result<()> {
        let parsed = Wav::parse(wav(1, 16000, b"", &vec![0; 40000]))?;
        assert_eq!(parsed.seconds(), 2);
        assert_eq!(
            parsed.chunks(1).map(|c| c.len()).collect::<Vec<_>>(),
            [16000, 16000, 8000]
        );
        Ok(())
    }

    #[test]
    fn other_formats_are_refused() {
        assert!(Wav::parse(wav(2, 16000, b"", &[0])).is_err());
        assert!(Wav::parse(wav(1, 44100, b"", &[0])).is_err());
        assert!(Wav::parse(b"RIFF".to_vec()).is_err());
        assert!(Wav::parse(b"not a wav file at all".to_vec()).is_err());
    }
}
