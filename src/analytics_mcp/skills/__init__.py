"""Пакет скиллов — бизнес-логика этапов анализа."""

from analytics_mcp.skills.base import Skill, SkillRegistry, skill_registry
from analytics_mcp.skills.cleaning import DataCleaningSkill, cleaning_skill
from analytics_mcp.skills.insight import InsightGenerationSkill, insight_skill
from analytics_mcp.skills.loading import DataLoadingSkill, loading_skill
from analytics_mcp.skills.reporting import ReportingSkill, reporting_skill
from analytics_mcp.skills.visualization import VisualizationSkill, visualization_skill

__all__ = [
    "Skill", "SkillRegistry", "skill_registry",
    "DataLoadingSkill", "loading_skill",
    "DataCleaningSkill", "cleaning_skill",
    "VisualizationSkill", "visualization_skill",
    "InsightGenerationSkill", "insight_skill",
    "ReportingSkill", "reporting_skill",
]
