#!/usr/bin/env bash
# ==============================================================================
# init_decisions.sh - Issue Arbiter v2.0 记忆架构初始化脚本
# 用法:
#   ./init_decisions.sh
#   ./init_decisions.sh --stage <alpha|growth|mature> [--name <proj>] [--desc <positioning>]
#   ./init_decisions.sh --reset [--stage <alpha|growth|mature>] [--name <proj>] [--desc <positioning>]
# ==============================================================================
set -euo pipefail

STAGE=""
PROJ_NAME=""
POSITIONING=""
RESET_MODE=false
DEFAULT_POSITIONING="专注于高内聚、低维护负债的核心能力实现（请根据项目实际定位修改）。"

usage() {
  cat <<'EOF'
用法:
  ./init_decisions.sh
      交互式初始化向导（仅在 TTY 且未指定 --stage / --reset 时启用）

  ./init_decisions.sh --stage <alpha|growth|mature> [--name <proj>] [--desc <positioning>]
      静默初始化 .decisions/ 与 ~/.issue-arbiter/meta.md

  ./init_decisions.sh --reset [--stage <alpha|growth|mature>] [--name <proj>] [--desc <positioning>]
      重置 .decisions/（默认阶段为 alpha；清空 taste.jsonl 并重建 constitution.md 与 adr-index.md）

选项:
  -s, --stage <stage>   项目阶段: alpha | growth | mature
  -n, --name <name>     项目名称（默认自动探测 package.json / Cargo.toml / pyproject.toml / 目录名）
  -d, --desc <text>     项目核心定位描述
  -r, --reset           重置已有 .decisions/ 文件
  -h, --help            显示此帮助信息
EOF
}

require_opt_arg() {
  if [[ $# -lt 2 ]]; then
    echo "[ERROR] 选项 $1 需要一个参数值。" >&2
    exit 1
  fi
}

strip_cr() {
  printf '%s' "$1" | tr -d '\r'
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -s|--stage)
      require_opt_arg "$@"
      STAGE="$(strip_cr "$2")"
      shift 2
      ;;
    --stage=*)
      STAGE="$(strip_cr "${1#*=}")"
      shift
      ;;
    -n|--name)
      require_opt_arg "$@"
      PROJ_NAME="$(strip_cr "$2")"
      shift 2
      ;;
    --name=*)
      PROJ_NAME="$(strip_cr "${1#*=}")"
      shift
      ;;
    -d|--desc)
      require_opt_arg "$@"
      POSITIONING="$(strip_cr "$2")"
      shift 2
      ;;
    --desc=*)
      POSITIONING="$(strip_cr "${1#*=}")"
      shift
      ;;
    -r|--reset)
      RESET_MODE=true
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "[ERROR] 未知选项: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

# 若显式传入了 --stage，先做合法性校验（避免在幂等跳过分支静默忽略非法值）
validate_stage() {
  case "$1" in
    alpha|growth|mature) ;;
    *)
      echo "[ERROR] 无效的阶段参数: '$1'。允许值: alpha | growth | mature" >&2
      exit 1
      ;;
  esac
}

if [[ -n "${STAGE}" ]]; then
  validate_stage "${STAGE}"
fi

# 1. 检测 Git 仓库根目录
if git rev-parse --show-toplevel >/dev/null 2>&1; then
  REPO_ROOT="$(git rev-parse --show-toplevel | tr -d '\r')"
else
  REPO_ROOT="$(pwd | tr -d '\r')"
  echo "[WARN] 当前目录不是 Git 仓库，将使用当前目录作为项目根目录: ${REPO_ROOT}" >&2
fi

DECISIONS_DIR="${REPO_ROOT}/.decisions"
CONSTITUTION_FILE="${DECISIONS_DIR}/constitution.md"
TASTE_FILE="${DECISIONS_DIR}/taste.jsonl"
ADR_INDEX_FILE="${DECISIONS_DIR}/adr-index.md"
TODAY="$(date +%Y-%m-%d)"

# 2. 自动探测项目名（按 package.json -> Cargo.toml -> pyproject.toml -> 目录名）
detect_project_name() {
  local detected=""

  if [[ -f "${REPO_ROOT}/package.json" ]] && command -v node >/dev/null 2>&1; then
    detected="$(node -p "try { const p = JSON.parse(require('fs').readFileSync(process.argv[1], 'utf8')); typeof p.name === 'string' ? p.name : ''; } catch { '' }" "${REPO_ROOT}/package.json" 2>/dev/null | tr -d '\r' || true)"
  fi

  if [[ -z "${detected}" && -f "${REPO_ROOT}/Cargo.toml" ]]; then
    detected="$(awk '
      BEGIN { in_pkg = 0 }
      { gsub(/\r$/, "") }
      /^[[:space:]]*\[/ {
        in_pkg = ($0 ~ /^[[:space:]]*\[package\][[:space:]]*(#.*)?$/)
        next
      }
      in_pkg && /^[[:space:]]*name[[:space:]]*=/ {
        line = $0
        sub(/^[[:space:]]*name[[:space:]]*=[[:space:]]*/, "", line)
        if (line ~ /^"/) {
          sub(/^"/, "", line)
          sub(/".*$/, "", line)
        } else if (line ~ /^'\''/) {
          sub(/^'\''/, "", line)
          sub(/'\''.*$/, "", line)
        } else {
          sub(/[[:space:]]*(#.*)?$/, "", line)
        }
        print line
        exit
      }
    ' "${REPO_ROOT}/Cargo.toml" 2>/dev/null | tr -d '\r' || true)"
  fi

  if [[ -z "${detected}" && -f "${REPO_ROOT}/pyproject.toml" ]]; then
    detected="$(awk '
      BEGIN { in_sec = 0 }
      { gsub(/\r$/, "") }
      /^[[:space:]]*\[/ {
        in_sec = ($0 ~ /^[[:space:]]*\[(project|tool\.poetry)\][[:space:]]*(#.*)?$/)
        next
      }
      in_sec && /^[[:space:]]*name[[:space:]]*=/ {
        line = $0
        sub(/^[[:space:]]*name[[:space:]]*=[[:space:]]*/, "", line)
        if (line ~ /^"/) {
          sub(/^"/, "", line)
          sub(/".*$/, "", line)
        } else if (line ~ /^'\''/) {
          sub(/^'\''/, "", line)
          sub(/'\''.*$/, "", line)
        } else {
          sub(/[[:space:]]*(#.*)?$/, "", line)
        }
        print line
        exit
      }
    ' "${REPO_ROOT}/pyproject.toml" 2>/dev/null | tr -d '\r' || true)"
  fi

  if [[ -z "${detected}" ]]; then
    detected="$(basename "${REPO_ROOT}" | tr -d '\r')"
  fi

  printf '%s' "${detected}"
}

write_adr_index() {
  local stage_val="$1"
  cat <<EOF > "${ADR_INDEX_FILE}"
# ADR & Deferred Decision Index (历史裁决索引)

| ID | Date | Issue/PR | Topic | Verdict | Status | Flip Criteria |
| --- | --- | --- | --- | --- | --- | --- |
| INIT | ${TODAY} | - | 初始化 \`.decisions/\` 三层记忆底座（stage=${stage_val}） | - | Active | - |
EOF
}

write_constitution() {
  local name_val="$1"
  local stage_val="$2"
  local pos_val="$3"
  cat <<EOF > "${CONSTITUTION_FILE}"
# Project Constitution (L2 项目宪法)

- **project_name**: ${name_val}
- **stage**: ${stage_val}  # 可选值: alpha (ROI≥1.2) | growth (ROI≥1.8) | mature (ROI≥2.5)
- **initialized_at**: ${TODAY}

## Core Positioning (核心定位)
${pos_val}

## Non-Goals (明确不做的事 - Gate 0 直接拦截依据)
1. 拒绝缺乏真实高频场景支撑的过度抽象与投机性配置开关。
2. 拒绝与项目核心定位冲突、或显著增加长期维护负债的边缘需求。
3. 拒绝在缺少可量化翻转条件的情况下固化永久性架构妥协。
EOF
}

count_taste_entries() {
  if [[ ! -f "${TASTE_FILE}" ]]; then
    printf '0'
    return
  fi
  awk '{ gsub(/\r$/, "") } NF { c++ } END { print c + 0 }' "${TASTE_FILE}"
}

# 3. 初始化全局 L1 元方法论 (~/.issue-arbiter/meta.md)
GLOBAL_HOME="${HOME:-${USERPROFILE:-}}"
GLOBAL_DIR=""
GLOBAL_META=""
if [[ -n "${GLOBAL_HOME}" ]]; then
  GLOBAL_HOME="$(strip_cr "${GLOBAL_HOME}")"
  GLOBAL_DIR="${GLOBAL_HOME}/.issue-arbiter"
  GLOBAL_META="${GLOBAL_DIR}/meta.md"
  mkdir -p "${GLOBAL_DIR}"
  if [[ ! -f "${GLOBAL_META}" ]]; then
    SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    ASSET_META="${SCRIPT_DIR}/../assets/meta.md"
    if [[ -f "${ASSET_META}" ]]; then
      cp "${ASSET_META}" "${GLOBAL_META}"
      echo "[OK] 已从模板复制 L1 全局元方法论: ${GLOBAL_META}"
    else
      cat <<'EOF' > "${GLOBAL_META}"
# L1 Global Meta-Methodology (跨项目通用第一性原理底座)

1. **质疑先于优化**：永远不要完美地实现一个本不该存在的功能；能删代码解决的问题，绝不加配置开关。
2. **反讨好铁律**：面对不合理的 Issue，直言不讳地指出维护负债是对维护者最大的尊重，严禁为了显得“乐于助人”强行拼凑方案。
3. **证据压倒直觉**：历史 `git blame` 伤疤 > 静态代码阅读；可运行微脚本实测 > 技术博客观点；上游源码与 Open Issue > 官方宣传文案。
4. **一切皆有半衰期**：任何技术选型与限制都是特定规模与时间窗口下的局部最优解，所有拒绝与暂缓都必须留下可量化的“翻转开关”。
5. **对事冷酷，对人温和**：内部推理用最严苛的数学与工程底线算账；对外社区沟通保持谦逊、透明与感激。
EOF
      echo "[OK] 已生成 L1 全局元方法论: ${GLOBAL_META}"
    fi
  fi
else
  echo "[WARN] 未检测到 HOME 或 USERPROFILE 环境变量，跳过 L1 全局元方法论初始化。" >&2
fi

# 4. 幂等跳过检查：constitution.md 已存在且非 --reset
if [[ -f "${CONSTITUTION_FILE}" && "${RESET_MODE}" == false ]]; then
  repaired=()
  if [[ ! -f "${TASTE_FILE}" ]]; then
    : > "${TASTE_FILE}"
    repaired+=("taste.jsonl")
  fi
  if [[ ! -f "${ADR_INDEX_FILE}" ]]; then
    existing_stage="$(awk '
      { gsub(/\r$/, "") }
      /^([-*][[:space:]]+)?(\*\*)?stage(\*\*)?[[:space:]]*:/ {
        val = $0
        sub(/^([-*][[:space:]]+)?(\*\*)?stage(\*\*)?[[:space:]]*:[[:space:]]*/, "", val)
        sub(/[[:space:]]*#.*$/, "", val)
        sub(/[[:space:]]+$/, "", val)
        print val
        exit
      }
    ' "${CONSTITUTION_FILE}" 2>/dev/null || true)"
    case "${existing_stage}" in
      alpha|growth|mature) ;;
      *) existing_stage="mature" ;;
    esac
    write_adr_index "${existing_stage}"
    repaired+=("adr-index.md")
  fi

  if [[ ${#repaired[@]} -gt 0 ]]; then
    echo "[OK] 检测到已有 ${CONSTITUTION_FILE}，未覆盖现有文件；已补齐缺失文件: ${repaired[*]}"
  else
    echo "[INFO] 检测到已有 ${CONSTITUTION_FILE}，跳过初始化（如需重置请使用 --reset）。"
  fi
  exit 0
fi

# 5. 交互向导或静默/重置默认值解析
DETECTED_NAME="$(detect_project_name)"

if [[ -t 0 && -z "${STAGE}" && "${RESET_MODE}" == false ]]; then
  echo "============================================================"
  echo "Issue Arbiter v2.0 交互式初始化向导"
  echo "项目根目录: ${REPO_ROOT}"
  echo "============================================================"

  if [[ -z "${PROJ_NAME}" ]]; then
    read -r -p "项目名称 [${DETECTED_NAME}]: " input_name || true
    input_name="$(strip_cr "${input_name:-}")"
    PROJ_NAME="${input_name:-${DETECTED_NAME}}"
  fi

  echo "请选择项目当前生命周期阶段:"
  echo "  1) alpha  (早期验证，ROI >= 1.2)"
  echo "  2) growth (成长期，ROI >= 1.8) [默认]"
  echo "  3) mature (成熟/核心基建期，ROI >= 2.5)"
  read -r -p "输入选项 [1-3 或 alpha/growth/mature，默认 2]: " input_stage || true
  input_stage="$(strip_cr "${input_stage:-}")"
  case "${input_stage}" in
    ""|"2"|"growth") STAGE="growth" ;;
    "1"|"alpha")    STAGE="alpha" ;;
    "3"|"mature")   STAGE="mature" ;;
    *)              STAGE="${input_stage}" ;;
  esac
  validate_stage "${STAGE}"

  if [[ -z "${POSITIONING}" ]]; then
    read -r -p "核心定位描述 [默认通用定位]: " input_desc || true
    input_desc="$(strip_cr "${input_desc:-}")"
    POSITIONING="${input_desc:-${DEFAULT_POSITIONING}}"
  fi
else
  if [[ -z "${STAGE}" ]]; then
    if [[ "${RESET_MODE}" == true ]]; then
      STAGE="alpha"
    else
      STAGE="growth"
    fi
  fi
  validate_stage "${STAGE}"
  if [[ -z "${PROJ_NAME}" ]]; then
    PROJ_NAME="${DETECTED_NAME}"
  fi
  if [[ -z "${POSITIONING}" ]]; then
    POSITIONING="${DEFAULT_POSITIONING}"
  fi
fi

# 6. 写入 .decisions/ 目录
mkdir -p "${DECISIONS_DIR}"

if [[ "${RESET_MODE}" == true ]]; then
  cleared_count="$(count_taste_entries)"
  echo "[RESET] 正在重置 ${DECISIONS_DIR}（清空 taste.jsonl 中的 ${cleared_count} 条既有记录）..."
  write_constitution "${PROJ_NAME}" "${STAGE}" "${POSITIONING}"
  : > "${TASTE_FILE}"
  write_adr_index "${STAGE}"
  taste_count=0
else
  write_constitution "${PROJ_NAME}" "${STAGE}" "${POSITIONING}"
  if [[ ! -f "${TASTE_FILE}" ]]; then
    : > "${TASTE_FILE}"
  fi
  if [[ ! -f "${ADR_INDEX_FILE}" ]]; then
    write_adr_index "${STAGE}"
  fi
  taste_count="$(count_taste_entries)"
fi

global_summary="${GLOBAL_META:-<skipped: HOME unset>}"

cat <<EOF
✅ Issue Arbiter 记忆架构已就绪 (${REPO_ROOT}):
   ├── L1 (Global):  ${global_summary}
   ├── L2 (Project): .decisions/constitution.md (stage=${STAGE})
   ├── L3 (Taste):   .decisions/taste.jsonl (${taste_count} entries)
   └── L4 (Index):   .decisions/adr-index.md
EOF
