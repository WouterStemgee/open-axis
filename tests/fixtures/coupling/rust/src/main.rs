mod cli;

use shop::config::Config;
use shop::orders::total;

fn main() {
    let config = Config::load();
    cli::show(total(&config));
}
