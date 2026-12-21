<!-- abc-score-writer:begin (managed by install.sh; edits inside are replaced) -->
# This is a song workspace

This project runs the `abc-score-writer` skill. It is not the skill's source
repository.

- Skill: `.opencode/skills/abc-score-writer/SKILL.md`
- Output: `songs/<run>/out.zip`

## Start a song

Give the agent the lyrics and the style, then ask for the score:

    Write the ABC score for the lyrics+style in <file>

In OpenCode, use the `song` agent. In Claude Code, use `/abc-score-writer`.

## Use the skill, do not improvise

- Read the skill's `SKILL.md` and follow its loop.
- Run the skill's scripts. Do not write ABC notes by hand.
- Never edit `song.abc`. Change the smallest input and recompile.
- If a tool fails, report the error. Do not work around it with hand-written
  music.
- Put each song in its own folder under `songs/`.

## What this project is not

- Not the skill's source. A reinstall replaces the skill folder.
- Not a general music project. Questions outside a score are chat.
<!-- abc-score-writer:end -->
