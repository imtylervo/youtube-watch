//! The installed language packs: `vi.tzf`, `en-es-it-pt.tzf`, named after the languages they hold.

use std::fs;
use std::path::{Path, PathBuf};

use anyhow::{Context, Result};

#[derive(Debug, PartialEq)]
pub struct Pack {
    pub path: PathBuf,
    pub langs: Vec<String>,
}

fn langs_of(path: &Path) -> Option<Vec<String>> {
    if path.extension()? != "tzf" {
        return None;
    }
    Some(path.file_stem()?.to_str()?.split('-').map(str::to_lowercase).collect())
}

/// The packs in `dir`; those with fewer languages first, so a language's own pack is preferred.
pub fn installed(dir: &Path) -> Result<Vec<Pack>> {
    let entries = fs::read_dir(dir).with_context(|| format!("failed to read {}", dir.display()))?;
    let mut packs = Vec::new();
    for entry in entries {
        let path = entry?.path();
        if let Some(langs) = langs_of(&path) {
            packs.push(Pack { path, langs });
        }
    }
    packs.sort_by(|a, b| (a.langs.len(), &a.path).cmp(&(b.langs.len(), &b.path)));
    Ok(packs)
}

/// `lang` without its region or script: `en` for `en-US`, `vi` for `vi_VN`.
pub fn base(lang: &str) -> String {
    lang.split(['-', '_']).next().unwrap_or(lang).to_lowercase()
}

/// The pack for `lang`; a region is ignored.
pub fn find<'p>(packs: &'p [Pack], lang: &str) -> Result<&'p Pack> {
    let base = base(lang);
    packs
        .iter()
        .find(|p| p.langs.contains(&base))
        .with_context(|| format!("no language pack for {lang:?}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pack(name: &str) -> Pack {
        let path = PathBuf::from(name);
        Pack {
            langs: langs_of(&path).unwrap_or_default(),
            path,
        }
    }

    #[test]
    fn a_pack_is_found_by_language_with_or_without_region() -> Result<()> {
        let packs = [pack("vi.tzf"), pack("en-es-it-pt.tzf")];
        assert_eq!(find(&packs, "vi")?.path, Path::new("vi.tzf"));
        assert_eq!(find(&packs, "en-US")?.path, Path::new("en-es-it-pt.tzf"));
        assert_eq!(find(&packs, "vi_VN")?.path, Path::new("vi.tzf"));
        Ok(())
    }

    #[test]
    fn a_language_without_a_pack_is_an_error() {
        assert!(find(&[pack("vi.tzf")], "ja").is_err());
        assert!(find(&[], "vi").is_err());
    }

    #[test]
    fn other_model_files_are_not_packs() {
        assert_eq!(langs_of(Path::new("silero_vad.onnx")), None);
        assert_eq!(langs_of(Path::new("vi.tzf.gz")), None);
    }
}
