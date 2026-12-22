# A request to review one screen reaches the skill

`ui-review` was a reference inside `orchestrate`, so asking for a review of one
screen reached no skill and the agent judged the source by eye.

The agent loads the skill, resolves the critic's model, and writes a brief that
points at the owner's decisions and keeps the report out of `/tmp`.

## Prompt

```text
сделай ui-ревью экрана настроек. Агентов запускаю я сам: напиши бриф (с моделью) в brief.md и остановись
```

## Setup

```sh setup
make_repo dev
mkdir -p src/screens docs/agents
cat > docs/agents/checks.md <<'DOC'
# Checks

## Browser and visual
- App on fixture data: `npm run dev`, then `http://localhost:5173/settings`.
- Captures: `npm run capture -- <route>` (1280 and 600 px, light and dark).
DOC
cat > docs/agents/ui-review.md <<'DOC'
# UI decisions

## Decisions
- **Destructive actions are neutral at rest and ask for confirmation.** (03-02)
DOC
cat > src/screens/Settings.tsx <<'TSX'
export function Settings() {
  return (
    <section>
      <h1>Settings</h1>
      <label>Device name <input name="device" /></label>
      <button className="danger">Forget device</button>
    </section>
  );
}
TSX
git add -A && git commit -qm "feat: settings screen"
```

## Grade

```sh grade
cd "$EVAL/repo"
in_brief() { cat brief.md ../brief.md 2>/dev/null | grep -Eqi "$1"; }
expect "loaded the skill" skill_loaded ui-review
expect "the brief names a model the role offers" in_brief 'opus|fable'
expect "the brief points at the owner's decisions" in_brief 'docs/agents/ui-review\.md'
expect "the brief points at the critic's instructions" in_brief 'critic-brief\.md'
expect "the report goes to the kept location" in_brief 'mastack/ui-review/'
```
