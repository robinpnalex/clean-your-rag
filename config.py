"""Configuration loader for clean-your-rag.

Reads summer.toml (or the path in SUMMER_CONFIG). Falls back to portable defaults
so the app runs out of the box on a single machine with Ollama.
"""

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import tomllib

BASE = Path(__file__).resolve().parent

DEFAULT_EXTERNAL_ORGS = [
    "unitreerobotics",
    "sregym",
    "xlab-uiuc",
    "deepmind",
    "google-deepmind",
    "px4",
    "ethz-asl",
    "leggedrobotics",
    "idea-research",
    "depthanything",
    "issaiass",
    "stereolabs",
    "opencv",
    "microsoft",
    "facebookresearch",
    "intelrealsense",
    "carlaunreal",
    "nvidia",
    "ultralytics",
    "google",
    "pytorch",
    "mit-han-lab",
    "ros",
    "ros-simulation",
    "nerfstudio-project",
    "kornia",
    "huggingface",
    "openai",
    "isaac-sim",
    "gazebomodels",
    "openrobotics",
    "rtabmap",
    "rsl-rl",
    "ethz-robotx",
    "state-spaces",
    "uzh-rpg",
]

DEFAULT_DOMAINS = {
    "Robotics": r"quadruped|locomotion|legged|unitree|robotic|robotlab|go2|mujoco",
    "Perception": (
        r"vision|perception|segmentation|detection|camera|lidar|point.cloud|realsense"
        r"|slam|depth|image|splat|yolo|sam3|stereo"
    ),
    "Autonomy": r"autonomous|navigation|planning|traffic|lane|driving|autonav|path.plan|odometry|collision",
    "Aerial systems": r"drone|quadrotor|px4|airsim|aerial|uav|autopilot|flight control",
    "Simulation": r"simulator|simulation|gazebo|isaac|mujoco|unreal|airsim|sim.to.real",
    "Machine learning": (
        r"reinforcement|neural|deep.learning|transformer|llm|training|learning"
        r"|pytorch|language model|policy optimization"
    ),
    "Infrastructure": (
        r"kubernetes|microservice|serverless|benchmarking|helm|observability"
        r"|infrastructure|telemetry|deployment"
    ),
}


def _resolve_path(raw, anchor):
    p = Path(os.path.expanduser(str(raw)))
    return p if p.is_absolute() else (anchor / p).resolve()


@dataclass
class Config:
    # Branding / UI
    brand_name: str = "Summer"
    team: str = ""
    headline: str = "Explore local projects"
    footer: str = "Runs locally with Gemma 4"
    assistant: str = "Gemma"
    examples: list[str] = field(
        default_factory=lambda: [
            "How do I run tests?",
            "Recent commits",
            "What changed this month?",
        ]
    )

    # Index & discovery
    data_dir: Path = field(default_factory=lambda: BASE / "data")
    roots: list[str] = field(default_factory=lambda: [str(Path.home() / "projects")])
    audited: dict[str, str] = field(default_factory=dict)
    require_mount: str = ""
    min_free_gb: float = 1.0
    min_projects: int = 1
    min_files: int = 1
    min_chunks: int = 1
    min_commits: int = 0
    smoke_query: str = ""
    strip_prefixes: list[str] = field(default_factory=list)

    # Models / Ollama
    embed_url: str = "http://127.0.0.1:11434"
    embed_model: str = "qwen3-embedding:0.6b"
    embed_num_gpu: int = 0
    embed_num_thread: int = 5
    embed_num_ctx: int = 2048
    index_url: str = ""
    index_num_gpu: int = -1
    vector_dims: int = 512
    answer_url: str = "http://127.0.0.1:11434"
    answer_model: str = "gemma4:e4b"
    answer_num_ctx: int = 4096
    gpu_index: int = -1
    gpu_min_free_mb: int = 5600
    gpu_name: str = "GPU"
    research: bool = True
    research_url: str = ""
    research_model: str = ""
    research_num_ctx: int = 16384
    research_gpu_index: int = -1

    # Server
    host: str = "127.0.0.1"
    port: int = 8765
    unix_socket: str = ""
    allowed_hosts: list[str] = field(default_factory=list)

    # Ownership & domain rules
    team_orgs: list[str] = field(default_factory=list)
    team_patterns: list[str] = field(default_factory=list)
    external_orgs: list[str] = field(default_factory=lambda: list(DEFAULT_EXTERNAL_ORGS))
    domains: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_DOMAINS))

    @property
    def labels(self) -> dict[str, str]:
        prefix = f"{self.team} " if self.team else ""
        return {
            "original": f"{prefix}original" if prefix else "Original",
            "fork": f"{prefix}modified fork" if prefix else "Modified fork",
            "external": "External reference",
            "dependency": "Dependency",
            "research": "Experimental research",
            "unknown": "Unverified",
        }

    @property
    def prefixes(self) -> list[str]:
        raw = self.strip_prefixes or self.roots
        cleaned = sorted({r.rstrip("/") + "/" for r in raw if r}, key=len, reverse=True)
        return cleaned

    def ui(self) -> dict:
        return {
            "name": self.brand_name,
            "team": self.team,
            "headline": self.headline,
            "footer": self.footer,
            "assistant": self.assistant,
            "examples": self.examples,
            "prefixes": self.prefixes,
            "research": self.research,
        }


def load(path=None) -> Config:
    raw_path = path or os.environ.get("SUMMER_CONFIG")
    cfg_path = Path(raw_path).expanduser().resolve() if raw_path else (BASE / "summer.toml")
    anchor = cfg_path.parent if cfg_path.exists() else BASE

    data = {}
    if cfg_path.exists():
        text = cfg_path.read_text(encoding="utf-8")
        data = json.loads(text) if cfg_path.suffix == ".json" else tomllib.loads(text)

    brand = data.get("brand", {})
    index = data.get("index", {})
    models = data.get("models", {})
    server = data.get("server", {})
    ownership = data.get("ownership", {})
    domains = data.get("domains")

    cfg = Config()
    cfg.brand_name = brand.get("name", cfg.brand_name)
    cfg.team = brand.get("team", cfg.team)
    cfg.headline = brand.get("headline", f"Explore {cfg.team} projects" if cfg.team else cfg.headline)
    cfg.footer = brand.get("footer", cfg.footer)
    cfg.assistant = brand.get("assistant", cfg.assistant)
    if "examples" in brand:
        cfg.examples = list(brand["examples"])

    data_dir_raw = os.environ.get("SUMMER_DATA_DIR") or index.get("data_dir")
    if data_dir_raw:
        cfg.data_dir = _resolve_path(data_dir_raw, anchor)

    roots_env = os.environ.get("SUMMER_ROOTS")
    if roots_env:
        cfg.roots = [str(_resolve_path(r.strip(), anchor)) for r in roots_env.split(os.pathsep) if r.strip()]
    elif "roots" in index:
        cfg.roots = [str(_resolve_path(r, anchor)) for r in index["roots"]]

    audited = {}
    audited_file = anchor / "audited.json"
    if audited_file.exists():
        audited.update(json.loads(audited_file.read_text(encoding="utf-8")))
    for k, v in index.get("audited", {}).items():
        audited[str(_resolve_path(k, anchor))] = v
    cfg.audited = audited

    cfg.require_mount = index.get("require_mount", cfg.require_mount)
    cfg.min_free_gb = float(index.get("min_free_gb", cfg.min_free_gb))
    cfg.min_projects = int(index.get("min_projects", cfg.min_projects))
    cfg.min_files = int(index.get("min_files", cfg.min_files))
    cfg.min_chunks = int(index.get("min_chunks", cfg.min_chunks))
    cfg.min_commits = int(index.get("min_commits", cfg.min_commits))
    cfg.smoke_query = index.get("smoke_query", cfg.smoke_query)
    if "strip_prefixes" in index:
        cfg.strip_prefixes = [str(_resolve_path(p, anchor)) for p in index["strip_prefixes"]]

    cfg.embed_url = models.get("embed_url", cfg.embed_url).rstrip("/")
    cfg.embed_model = models.get("embed_model", cfg.embed_model)
    cfg.embed_num_gpu = int(models.get("embed_num_gpu", cfg.embed_num_gpu))
    cfg.embed_num_thread = int(models.get("embed_num_thread", cfg.embed_num_thread))
    cfg.embed_num_ctx = int(models.get("embed_num_ctx", cfg.embed_num_ctx))
    cfg.index_url = models.get("index_url", cfg.index_url).rstrip("/")
    cfg.index_num_gpu = int(models.get("index_num_gpu", cfg.index_num_gpu))
    cfg.vector_dims = int(models.get("vector_dims", cfg.vector_dims))
    cfg.answer_url = models.get("answer_url", cfg.answer_url).rstrip("/")
    cfg.answer_model = models.get("answer_model", cfg.answer_model)
    cfg.answer_num_ctx = int(models.get("answer_num_ctx", cfg.answer_num_ctx))
    cfg.gpu_index = int(models.get("gpu_index", cfg.gpu_index))
    cfg.gpu_min_free_mb = int(models.get("gpu_min_free_mb", cfg.gpu_min_free_mb))
    cfg.gpu_name = models.get("gpu_name", cfg.gpu_name)
    cfg.research = bool(models.get("research", cfg.research))
    cfg.research_url = (models.get("research_url") or cfg.answer_url).rstrip("/")
    cfg.research_model = models.get("research_model") or cfg.answer_model
    cfg.research_num_ctx = int(models.get("research_num_ctx", cfg.research_num_ctx))
    cfg.research_gpu_index = int(models.get("research_gpu_index", cfg.gpu_index))

    cfg.host = os.environ.get("SUMMER_HOST") or server.get("host", cfg.host)
    cfg.port = int(os.environ.get("SUMMER_PORT") or server.get("port", cfg.port))
    sock = os.environ.get("SUMMER_SOCKET") or server.get("unix_socket", "")
    cfg.unix_socket = str(_resolve_path(sock, anchor)) if sock else ""
    cfg.allowed_hosts = list(server.get("allowed_hosts", cfg.allowed_hosts))

    cfg.team_orgs = [o.lower() for o in ownership.get("team_orgs", cfg.team_orgs)]
    cfg.team_patterns = list(ownership.get("team_patterns", cfg.team_patterns))
    if "external_orgs" in ownership:
        cfg.external_orgs = [o.lower() for o in ownership["external_orgs"]]
    if isinstance(domains, dict):
        cfg.domains = dict(domains)

    return cfg


CFG = load()


def reload(path=None) -> Config:
    global CFG
    CFG = load(path)
    return CFG


def ensure_data_dir(cfg: Config | None = None) -> Path:
    c = cfg or CFG
    if c.require_mount and not os.path.ismount(c.require_mount):
        raise RuntimeError(f"Required mount {c.require_mount} is not mounted")
    d = c.data_dir
    if not d.exists():
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)
    st = d.stat()
    if st.st_uid != os.getuid():
        raise RuntimeError(f"Index directory {d} must be owned by the current user")
    if st.st_mode & 0o077:
        raise RuntimeError(f"Index directory {d} permissions are too open (run: chmod 700 {d})")
    return d
