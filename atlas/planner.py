"""Week overview: the facts the model needs to plan a week.

Division of labour:
  - Code does what code is good at: exact dates, grouping, counting.
  - The model does what it's good at: judging priorities, spreading work out,
    writing a readable plan.
So this module never "plans". It returns a clean, structured overview, and
the model turns that into a day-by-day plan.
"""

from datetime import date, timedelta


def week_overview(tasks: list[dict], start: date, days: int = 7) -> dict:
    end = start + timedelta(days=days - 1)
    by_day = {
        (start + timedelta(days=i)).isoformat(): {
            "weekday": (start + timedelta(days=i)).strftime("%A"),
            "due": [],
        }
        for i in range(days)
    }
    overdue, later, undated = [], [], []

    for task in tasks:
        if task["done"]:
            continue
        item = {"id": task["id"], "title": task["title"], "due_date": task["due_date"]}
        if not task["due_date"]:
            undated.append(item)
            continue
        due = date.fromisoformat(task["due_date"])
        if due < start:
            overdue.append(item)
        elif due > end:
            later.append(item)
        else:
            by_day[task["due_date"]]["due"].append(item)

    return {
        "week": f"{start.isoformat()} to {end.isoformat()}",
        "overdue": overdue,
        "days": by_day,
        "due_after_this_week": later,
        "no_due_date": undated,
    }
