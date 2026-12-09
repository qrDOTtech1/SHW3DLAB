use serde::{Deserialize, Serialize};

#[derive(Serialize, Deserialize, Clone, Debug, Default)]
#[serde(default)]
pub struct Block {
    pub id: String,
    pub title: String,
    pub project_id: Option<String>,
    pub project: String,
    pub tags: Vec<String>,
    pub start: String,
    pub duration_min: u32,
    pub estimated_usd: f64,
    /// "mesure" | "hypothese" | "aucun"
    pub basis: String,
    /// Enjeu non garanti (ex. cagnotte d'un concours), jamais compte comme un gain.
    pub stake: String,
    pub actual_usd: Option<f64>,
    pub rationale: String,
    pub steps: Vec<String>,
    pub done: bool,
    pub notes: String,
    pub completed_at: Option<String>,
}

#[derive(Serialize, Deserialize, Clone, Debug, Default)]
#[serde(default)]
pub struct DayPlan {
    pub date: String,
    pub blocks: Vec<Block>,
    pub summary: String,
    pub generated_by: String,
    pub generated_at: String,
    pub generation: u32,
}
