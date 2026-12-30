//! Transcribe a 16 kHz mono WAV with tinyasr into the `transcript.txt` lines of youtube-watch.
//!
//! The output file appears only after the whole audio is transcribed (written to a `.part` file, then
//! renamed), so a crash leaves no file and a failing exit status, never a cut transcript.

mod packs;
mod transcript;
mod wav;

use std::fs;
use std::path::{Path, PathBuf};
use std::thread;

use anyhow::{Context, Result, anyhow, bail};
use tinyasr::{DEFAULT_BEAM, Models, Transcription, lid};

use crate::transcript::Transcript;
use crate::wav::Wav;

const USAGE: &str = "usage: tinyasr-txt AUDIO.wav --models DIR --out FILE [--lang CODE] [--prompt \"Name, Name\"]
       tinyasr-txt --check --models DIR [--lang CODE]";
/// Audio handed to the recognizer at a time.
const CHUNK_SECONDS: usize = 30;
/// Audio the language is detected from; tinylid hears the first 30 s of speech in it.
const DETECT_SECONDS: usize = 180;

#[derive(Debug, Default, PartialEq)]
struct Args {
    audio: Option<PathBuf>,
    models: Option<PathBuf>,
    out: Option<PathBuf>,
    lang: Option<String>,
    prompt: Option<String>,
    check: bool,
}

fn parse(args: &[String]) -> Result<Args> {
    let mut parsed = Args::default();
    let mut rest = args.iter();
    while let Some(arg) = rest.next() {
        let mut value = || rest.next().cloned().with_context(|| format!("{arg} needs a value"));
        match arg.as_str() {
            "--check" => parsed.check = true,
            "--models" => parsed.models = Some(value()?.into()),
            "--out" => parsed.out = Some(value()?.into()),
            "--lang" => parsed.lang = Some(value()?),
            "--prompt" => parsed.prompt = Some(value()?),
            flag if flag.starts_with("--") => bail!("unknown option {flag}\n{USAGE}"),
            _ if parsed.audio.is_none() => parsed.audio = Some(arg.into()),
            _ => bail!("more than one audio file\n{USAGE}"),
        }
    }
    Ok(parsed)
}

/// Runs the command line `args` (without the program name).
pub fn run(args: &[String]) -> Result<()> {
    let args = parse(args)?;
    let models = args.models.as_deref().context(USAGE)?;
    let packs = packs::installed(models)?;
    if args.check {
        return match &args.lang {
            Some(lang) => packs::find(&packs, lang).map(drop),
            None if packs.is_empty() => bail!("no language pack in {}", models.display()),
            None => Ok(()),
        };
    }
    let audio = args.audio.as_deref().context(USAGE)?;
    let out = args.out.as_deref().context(USAGE)?;

    let wav = Wav::read(audio)?;
    let lang = match args.lang {
        Some(lang) => lang,
        None => match detect(&wav, models)? {
            Some(lang) => lang,
            None => return save(out, ""), // no speech at all
        },
    };
    let pack = packs::find(&packs, &lang)?;
    let lang = packs::base(&lang);
    let text = transcribe(&wav, models, &pack.path, &lang, args.prompt.as_deref())?;
    save(out, &text)?;
    eprintln!("language: {lang}");
    Ok(())
}

fn threads() -> usize {
    thread::available_parallelism().map_or(4, usize::from).min(8)
}

fn vad_path(models: &Path) -> PathBuf {
    models.join("silero_vad.onnx")
}

/// The language spoken; `None` when there is no speech. Every language counts, not only those of the
/// installed packs, so that speech without a pack is an error and not a made-up transcript.
fn detect(wav: &Wav, models: &Path) -> Result<Option<String>> {
    let path = models.join("tinylid.bin");
    let mut model = lid::Model::from_file(&path).map_err(|e| anyhow!("{}: {e}", path.display()))?;
    let vad = fs::read(vad_path(models)).context("failed to read the VAD model")?;
    model.set_vad(&vad).map_err(|e| anyhow!("VAD model: {e}"))?;
    model.set_threads(threads());
    let mut start = Vec::new();
    for chunk in wav.chunks(CHUNK_SECONDS).take(DETECT_SECONDS / CHUNK_SECONDS) {
        start.extend(chunk);
    }
    if let Some((lang, _)) = model.detect(&start, &[]) {
        return Ok(Some(lang));
    }
    // a long intro without speech: look further, one chunk at a time
    let later = wav.chunks(CHUNK_SECONDS).skip(DETECT_SECONDS / CHUNK_SECONDS);
    Ok(later
        .into_iter()
        .find_map(|chunk| model.detect(&chunk, &[]))
        .map(|(lang, _)| lang))
}

fn transcribe(wav: &Wav, models: &Path, pack: &Path, lang: &str, prompt: Option<&str>) -> Result<String> {
    let mut asr = Models::load_file(pack, vad_path(models)).map_err(|e| anyhow!("{}: {e}", pack.display()))?;
    asr.set_threads(threads());
    let mut recognizer = Transcription::new(&asr, lang, DEFAULT_BEAM).map_err(|e| anyhow!(e))?;
    let names: Vec<&str> = prompt
        .unwrap_or_default()
        .split(',')
        .map(str::trim)
        .filter(|n| !n.is_empty())
        .collect();
    recognizer.set_context_phrases(&names, tinyasr::DEFAULT_CONTEXT_SCORE);

    let mut transcript = Transcript::new(wav.seconds() >= 3600);
    for chunk in wav.chunks(CHUNK_SECONDS) {
        recognizer.push(&chunk);
        for piece in recognizer.by_ref() {
            transcript.add(&piece);
        }
    }
    recognizer.finish();
    for piece in recognizer.by_ref() {
        transcript.add(&piece);
    }
    Ok(transcript.finish())
}

fn save(out: &Path, text: &str) -> Result<()> {
    let mut part = out.as_os_str().to_owned();
    part.push(".part");
    let part = PathBuf::from(part);
    let saved = fs::write(&part, text).and_then(|()| fs::rename(&part, out));
    if saved.is_err() {
        let _ = fs::remove_file(&part); // best effort: the write error below is what matters
    }
    saved.with_context(|| format!("failed to write {}", out.display()))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(line: &[&str]) -> Vec<String> {
        line.iter().map(ToString::to_string).collect()
    }

    #[test]
    fn reads_the_same_options_as_the_whisper_scripts() -> Result<()> {
        let got = parse(&args(&[
            "a.wav",
            "--models",
            "m",
            "--lang",
            "vi",
            "--prompt",
            "Godot, Huế",
            "--out",
            "t.txt",
        ]))?;
        assert_eq!(got.audio, Some("a.wav".into()));
        assert_eq!(got.lang.as_deref(), Some("vi"));
        assert_eq!(got.prompt.as_deref(), Some("Godot, Huế"));
        assert_eq!(got.out, Some("t.txt".into()));
        Ok(())
    }

    #[test]
    fn refuses_unknown_options_and_missing_values() {
        assert!(parse(&args(&["--nope"])).is_err());
        assert!(parse(&args(&["a.wav", "--out"])).is_err());
        assert!(parse(&args(&["a.wav", "b.wav"])).is_err());
    }

    #[test]
    fn a_failed_run_leaves_no_output_file() -> Result<()> {
        let dir = std::env::temp_dir().join(format!("tinyasr-txt-{}", std::process::id()));
        fs::create_dir_all(&dir)?;
        let out = dir.join("t.txt");
        fs::write(dir.join("vi.tzf"), "not a model")?;
        fs::write(dir.join("a.wav"), "not audio")?;
        let run_args = ["a.wav", "--lang", "vi"].map(|a| {
            if a == "a.wav" {
                dir.join(a).display().to_string()
            } else {
                a.into()
            }
        });
        let mut line = run_args.to_vec();
        line.extend([
            "--models".into(),
            dir.display().to_string(),
            "--out".into(),
            out.display().to_string(),
        ]);
        assert!(run(&line).is_err());
        assert!(!out.exists());
        fs::remove_dir_all(&dir)?;
        Ok(())
    }
}
