# Dashboard redesign and assistant fixes

## Design
- Sidebar grouped by task (Find, Remove, Verify, Manage) instead of ten equal tabs. Below
  760 px it becomes a top bar.
- New Overview start page: risk counts, five highest findings, next steps. It uses the scan's own
  risk summary, so mock findings stay out of the counts.
- Findings: opens the newest scan, findings come before source details, six columns instead of
  nine, readable type names. In a narrow window each finding is a card.
- Report: empty groups are one line instead of four empty boxes.

## Second pass: less plain
- Dark theme by default with a light switch (saved in the browser's local storage). Every
  colour is a variable; text contrast is at least 4.5:1 in both themes (calculated).
- Line icons in the sidebar, status boxes and next steps.
- Risk panel on Overview and Findings: highest score on a 0-100 meter with the 30 and 60
  limits marked, and the split by level. Colour always comes with a label.
- Overview also shows finding states, where traces were found, and recent activity.
- Findings can be filtered by level or "To review". Sign-in page explains the app.
- A scan with only mock findings shows its scores under the label "test data, not real results".
  Mock and real findings are never added together.

## Assistant
- The page no longer stays blank while the model is being checked.
- A chat and a running answer survive a change of page. Signing out clears them.
- The wait shows elapsed seconds and, after 20 s, why it is slow.
- "Ask the assistant about this" on a finding fills in a question; it never sends by itself.
- Replies show bold text and lists. They are still never rendered as HTML or links.
- `propose_action` accepts finding_id 0 as "no finding" (llama3.2:3b sends it). Before, the
  tool failed and the model answered without looking at the findings.
- The prompt asks for `get_findings` before advice on what to remove first.
- `keep_alive` is 15 minutes, so the model is not reloaded between questions.

## Unchanged
- The assistant's tools and limits, the scan gate, and every preview, dry run and confirmation.
