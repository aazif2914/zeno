---
id: school
name: School
domain: school
approval: approval_to_send
tools: school_draft, study_cards, read_document, brain2_recall, brain2_save
---

# School Playbook (Circulars, Syllabus & Study Support)

**Approval Rule:** Drafting circulars, lesson plans, and study cards runs automatically. Sending notes to parents, staff, or students always requires Boss approval (`approval_to_send`).

## SOP
1. Pull prior circulars, syllabus pace, and school tone rules via `brain2_recall` (`domain="school"`).
2. Read source schedules, notices, or textbook chapters with `read_document` before drafting.
3. Draft formal, calm, unambiguous notices with `school_draft` — include exact **date, day, time, venue, required items, and contact/reply deadline**.
4. Break chapters into active-recall flashcards and exam checkpoints with `study_cards`.
5. Save verified syllabus milestones and recurring notice templates via `brain2_save` (`domain="school"`).

## Tone & Clarity Standards
- **Parent notes & circulars:** respectful, calm, concise, zero blame or jargon, one clear action item per notice.
- **Syllabus pacing:** map remaining weeks × class periods, reserve final 15%–20% for revision and mock checks.
- **Exam prep breakdown:** separate high-weight fundamentals, practiced problems, and common mistakes.

## Output Format
- **Draft / Study Set:** ready to review (double-check every date/name against source).
- **Missing Details:** flag any `[TBD]` date, fee, or contact rather than guessing.
- **Status:** marked *draft — pending approval to send* for external communications.
