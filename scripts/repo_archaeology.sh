#!/usr/bin/env bash
# ==============================================================================
# repo_archaeology.sh - Issue Arbiter v2.0 代码与历史决策考古脚本
# 用法:
#   ./repo_archaeology.sh <target_path_or_dir_or_keyword> [search_keyword]
# 输出硬上限: 严格 <= 150 行
# ==============================================================================
set -euo pipefail

usage() {
  cat <<'EOF'
用法:
  ./repo_archaeology.sh <target_path_or_dir_or_keyword> [search_keyword]

说明:
  - 若仅传一个参数，且该路径在磁盘上不存在（且不是 "."），则自动将其视为 search_keyword，目标目录设为 "."。
  - 总输出严格限制在 <= 150 行以内。
EOF
}

if [[ $# -eq 0 ]]; then
  usage >&2
  exit 1
fi

if [[ "$1" == "-h" || "$1" == "--help" ]]; then
  usage
  exit 0
fi

RAW_ARG1="$1"
RAW_ARG2="${2:-}"

if [[ -z "${RAW_ARG2}" && "${RAW_ARG1}" != "." && ! -e "${RAW_ARG1}" ]]; then
  TARGET="."
  KEYWORD="${RAW_ARG1}"
else
  TARGET="${RAW_ARG1}"
  KEYWORD="${RAW_ARG2}"
fi

# 非 Git 仓库时优雅降级退出
if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "[WARN] 当前目录不是 Git 仓库，跳过代码考古。" >&2
  exit 0
fi

REPO_ROOT="$(git rev-parse --show-toplevel | tr -d '\r')"
GUARD_PATTERN='TODO|FIXME|HACK|XXX|WORKAROUND|DO NOT|NEVER|BUG:|踩坑|绕过|历史原因|不要改|临时方案'

emit_report() {
  local log_out=""
  local guard_out=""
  local tracked_check=""
  local pickaxe_out=""
  local grep_log_out=""
  local adr_file="${REPO_ROOT}/.decisions/adr-index.md"
  local adr_out=""
  local remotes=""
  local gh_cmd_prefix=()
  local gh_issue_out=""
  local gh_pr_out=""
  local gh_issue_rc=0

  echo "============================================================"
  echo "Issue Arbiter Repo Archaeology"
  echo "Target: ${TARGET} | Keyword: ${KEYWORD:-<none>}"
  echo "============================================================"

  # [1/5] 近期变更意图
  echo ""
  echo "[1/5] 目标模块近期变更意图 (Last 5 Commits on ${TARGET})"
  log_out="$(git log -n 5 --date=short --pretty=format:'%h [%ad] %an: %s%n%-b' -- "${TARGET}" 2>/dev/null | sed '/^[[:space:]]*$/d' | head -n 30 || true)"
  if [[ -n "${log_out}" ]]; then
    printf '%s\n' "${log_out}"
  else
    echo "  (无匹配提交记录)"
  fi

  # [2/5] 防御性护栏与历史伤疤扫描
  echo ""
  echo "[2/5] 防御性护栏与历史伤疤扫描 (Guardrails & Workarounds)"
  tracked_check="$(git ls-files -- "${TARGET}" 2>/dev/null | head -n 1 || true)"
  if [[ -n "${tracked_check}" ]]; then
    guard_out="$(git grep -nEI -e "${GUARD_PATTERN}" -- "${TARGET}" 2>/dev/null | head -n 25 || true)"
  elif [[ -e "${TARGET}" ]]; then
    guard_out="$(grep -rnEI \
      --exclude-dir=.git \
      --exclude-dir=node_modules \
      --exclude-dir=dist \
      --exclude-dir=build \
      --exclude-dir=.venv \
      --exclude-dir=__pycache__ \
      -e "${GUARD_PATTERN}" -- "${TARGET}" 2>/dev/null | head -n 25 || true)"
  fi
  if [[ -n "${guard_out}" ]]; then
    printf '%s\n' "${guard_out}"
  else
    echo "  (未发现显式防御性注释/伤疤标记)"
  fi

  # [3/5] 关键符号/逻辑兴衰史
  echo ""
  echo "[3/5] 关键符号/逻辑兴衰史 (Pickaxe Search)"
  if [[ -z "${KEYWORD}" ]]; then
    echo "  (未提供 search_keyword，跳过 Pickaxe 检索)"
  else
    echo "  -- 代码增删变更 (-S):"
    pickaxe_out="$(git log -S"${KEYWORD}" -n 5 --date=short --pretty=format:'%h [%ad] %an: %s' --stat 2>/dev/null | head -n 18 || true)"
    if [[ -n "${pickaxe_out}" ]]; then
      printf '%s\n' "${pickaxe_out}"
    else
      echo "  (无代码级 Pickaxe 命中)"
    fi

    echo "  -- 提交信息匹配 (--grep):"
    grep_log_out="$(git log -F --grep="${KEYWORD}" -i -n 5 --oneline 2>/dev/null | head -n 12 || true)"
    if [[ -n "${grep_log_out}" ]]; then
      printf '%s\n' "${grep_log_out}"
    else
      echo "  (无提交信息命中)"
    fi
  fi

  # [4/5] 仓库历史决策归档匹配
  echo ""
  echo "[4/5] 仓库历史决策归档匹配 (.decisions/adr-index.md)"
  if [[ ! -f "${adr_file}" ]]; then
    echo "  (未发现 .decisions/adr-index.md，可先运行 init_decisions.sh 初始化)"
  elif [[ -n "${KEYWORD}" ]]; then
    adr_out="$(grep -iFC 2 -- "${KEYWORD}" "${adr_file}" 2>/dev/null | head -n 20 || true)"
    if [[ -n "${adr_out}" ]]; then
      printf '%s\n' "${adr_out}"
    else
      echo "  (未在 adr-index.md 中匹配到关键词: ${KEYWORD})"
    fi
  else
    adr_out="$(tail -n 15 "${adr_file}" 2>/dev/null || true)"
    if [[ -n "${adr_out}" ]]; then
      printf '%s\n' "${adr_out}"
    else
      echo "  (adr-index.md 为空)"
    fi
  fi

  # [5/5] 远端已关闭相似 Issue / PR 检索
  echo ""
  echo "[5/5] 远端已关闭相似 Issue / PR 检索 (via gh CLI, Optional)"
  if [[ -z "${KEYWORD}" ]]; then
    echo "  (未提供 search_keyword，跳过远端 Issue/PR 检索)"
  elif ! command -v gh >/dev/null 2>&1; then
    echo "  (未安装 gh CLI，跳过远端检索)"
  else
    remotes="$(git remote 2>/dev/null || true)"
    if [[ -z "${remotes}" ]]; then
      echo "  (当前仓库未配置 git remote，跳过远端检索)"
    else
      if command -v timeout >/dev/null 2>&1; then
        gh_cmd_prefix=(timeout 10)
      fi
      gh_issue_rc=0
      gh_issue_out="$("${gh_cmd_prefix[@]}" gh issue list --state closed --search="${KEYWORD}" --limit 5 --json number,title,closedAt --template '{{range .}}Issue #{{.number}} [{{.closedAt}}] {{.title}}{{"\n"}}{{end}}' 2>/dev/null)" || gh_issue_rc=$?
      if [[ ${gh_issue_rc} -ne 0 ]]; then
        echo "  (gh 检索不可用：未登录、离线、超时或非 GitHub 远端)"
      else
        gh_pr_out="$("${gh_cmd_prefix[@]}" gh pr list --state closed --search="${KEYWORD}" --limit 5 --json number,title,closedAt --template '{{range .}}PR #{{.number}} [{{.closedAt}}] {{.title}}{{"\n"}}{{end}}' 2>/dev/null || true)"
        combined_out="$(printf '%s\n%s\n' "${gh_issue_out}" "${gh_pr_out}" | sed '/^[[:space:]]*$/d' | head -n 15 || true)"
        if [[ -n "${combined_out}" ]]; then
          printf '%s\n' "${combined_out}"
        else
          echo "  (未检索到匹配的已关闭相似 Issue/PR)"
        fi
      fi
    fi
  fi
}

# 严格执行 <= 150 行硬上限（不提前 exit，避免触发 pipefail SIGPIPE）
emit_report | tr -d '\r' | awk '
  NR <= 149 { print; next }
  NR == 150 { line150 = $0; has150 = 1; next }
  { truncated = 1 }
  END {
    if (truncated) {
      print "... (已按 150 行上限截断)"
    } else if (has150) {
      print line150
    }
  }
'
