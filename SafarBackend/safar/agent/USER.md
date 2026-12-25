# User Profile Template (`USER.md`)

> Dynamic representation rendered **exclusively** from validated PostgreSQL/SQLite records (`agent_user_profiles`). Never persist mutable per-user Markdown files on disk.

## Confirmed Facts (User-Approved)

- **Preferred name:** {{preferred_name}}
- **Communication style:** {{communication_style}}
- **Preferred language:** {{preferred_language}}
- **Travel interests:** {{travel_interests}}
- **Budget preferences:** {{budget_preferences}}
- **Accommodation preferences:** {{accommodation_preferences}}
- **Transportation preferences:** {{transportation_preferences}}
- **Dietary requirements:** {{dietary_requirements}}
- **Accessibility requirements:** {{accessibility_requirements}}
- **Previous confirmed preferences:** {{confirmed_preferences}}

## Inferred Preferences (Non-Authoritative Hints)

- {{inferred_preferences}}
