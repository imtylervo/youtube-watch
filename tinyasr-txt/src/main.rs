//! Command line of `tinyasr-txt`; the work is in the library.
use std::process::ExitCode;

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match tinyasr_txt::run(&args) {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("tinyasr-txt: {e:#}");
            ExitCode::FAILURE
        }
    }
}
