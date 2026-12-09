//! Coeur de SHW Agent Ary, partage entre l'application et le serveur MCP (ary-mcp).
//! Les deux lisent et ecrivent les memes fichiers, avec le meme verrou.
pub mod ary;
pub mod engine;
pub mod journal;
pub mod paths;
pub mod link3d;
pub mod scoreboard;
pub mod settings;
pub mod sources;
pub mod state;
pub mod store;
pub mod tasks;
pub mod team;
