from django import forms

from apps.common.forms import FormSections, ReminderFormBase, RepeatFields
from apps.common.recurrence import form_initial
from config.settings import CustomFormRenderer

from .models import Task, TaskReminder
from .priority import level_for, levels


class TaskForm(FormSections, RepeatFields, forms.ModelForm):
    """A task, with how it recurs (RepeatFields, counted from its due date,
    or from today for one without)."""

    default_renderer = CustomFormRenderer
    use_required_attribute = False
    repeat_start_field = "due_date"

    # The dialog's two sections of fields (tasks/modal-form.html): Task,
    # what nearly every edit is for, and More options, where the template
    # puts the folder ahead of these and the repeat after them
    MAIN_FIELDS = ("title", "due_date", "due_time", "priority")
    MORE_FIELDS = ("status", "archived")

    archived = forms.TypedChoiceField(
        choices=[(False, "No"), (True, "Yes")],
        coerce=lambda x: x == "True",
        required=False,
        label="Archived",
    )

    status = forms.TypedChoiceField(
        choices=[(0, "Pending"), (1, "Completed")],
        coerce=int,
        required=False,
        label="Status",
    )

    priority = forms.IntegerField(
        widget=forms.Select(
            choices=[(level["value"], level["name"]) for level in levels()]
        ),
        initial=5,
        label="Priority",
    )

    class Meta:
        model = Task
        fields = (
            "folder",
            "title",
            "due_date",
            "due_time",
            "priority",
            "status",
            "archived",
        )
        widgets = {
            "title": forms.TextInput(
                attrs={"tabindex": "1", "autofocus": True, "class": "span3"}
            ),
            # The repeat labels ("Monthly on the second Tuesday") follow it
            "due_date": forms.DateInput(attrs={"type": "date", "x-model": "date"}),
            "due_time": forms.TimeInput(attrs={"type": "time"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Priority is chosen by its named level. The level the task's own
        # number falls in offers that number, so a task at 4 shows Normal
        # and stays at 4 when saved unchanged, rather than snapping to 5
        own = self.instance.priority if self.instance.pk else None
        if own is not None:
            mine = level_for(own)["slug"]
            self.fields["priority"].widget.choices = [
                (own if level["slug"] == mine else level["value"], level["name"])
                for level in levels()
            ]
        if self.is_bound:
            return
        # An instance of a recurring task opens on its template's rule; any
        # other task's weekly repeat would start on its due date's weekday
        template = self.instance.parent_task if self.instance.pk else None
        rule = template.rule if template else None
        if rule:
            self.initial.update(form_initial(rule))
        else:
            due = self.initial.get("due_date") or self.instance.due_date
            if due:
                self.initial.setdefault("weekdays", [str(due.weekday())])

    @property
    def more_summary(self):
        """What More options holds, said on its line while it is folded:
        Completed and Archived when the task is either, and Repeat when
        it repeats. The folder goes unsaid, as nearly every task has one."""
        parts = []
        if str(self["status"].value()) == "1":
            parts.append("Completed")
        if str(self["archived"].value()) == "True":
            parts.append("Archived")
        if self["repeat"].value():
            parts.append(str(self["repeat"].label))
        return ", ".join(parts)


class TaskReminderForm(ReminderFormBase):
    """One notification for a task."""

    class Meta(ReminderFormBase.Meta):
        model = TaskReminder

    def __init__(self, *args, task, timed=None, **kwargs):
        """``timed`` says whether the task has a due time as the dialog now
        has it (apps.common.forms.dialog_timing); left out, as saved."""
        if timed is None:
            timed = bool(task.due_time)
        # A task with only a due date is reminded of on the day itself
        # unless asked otherwise; calendar events keep the day before
        if not timed:
            kwargs["initial"] = {"amount": 0, **(kwargs.get("initial") or {})}
        super().__init__(*args, timed=timed, user=task.user, **kwargs)
        self.task = task
