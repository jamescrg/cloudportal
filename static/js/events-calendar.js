/**
 * FullCalendar Integration for the Calendar page
 * Alpine.js component for calendar initialization and interaction
 */

// The container that hosts the calendar (templates/calendar/content.html)
const CALENDAR_CONTAINER_ID = "events";

// Alpine initializes content htmx swaps in on its own (it watches the
// DOM), so the calendar's x-init runs once for each new container. No
// manual Alpine.initTree here: that ran x-init a second time and built a
// second grid inside the first.

// Phones get the grid's agenda view (listRolling) in place of both the
// month grid, which is unusable at that width, and the table list, which
// is not laid out for it; and a month of their own (phoneMonth): the grid
// with a dot under each day that holds something, and the chosen day's
// entries listed below it.
const PHONE_WIDTH = 768;
const PHONE_VIEWS = ["listRolling", "phoneMonth"];

function onPhone() {
  return window.innerWidth <= PHONE_WIDTH;
}

// The day the page was asked to open on (the home page's week strip
// links each day here as ?date=YYYY-MM-DD); null when it was not.
function requestedDate() {
  const date = new URLSearchParams(window.location.search).get("date");
  return date && /^\d{4}-\d{2}-\d{2}$/.test(date) ? date : null;
}

// If a phone lands on the table (the saved view is the list), fetch the
// calendar partial in its place; the saved view is left alone for the
// desktop. The partial's x-init then builds the agenda.
function preferAgendaOnPhone(container) {
  if (!onPhone() || !window.htmx) {
    return;
  }
  if (container && container.querySelector(".events-table")) {
    window.htmx.ajax("GET", "/calendar/calendar/", {
      target: "#" + CALENDAR_CONTAINER_ID,
      swap: "innerHTML",
    });
  }
}

document.addEventListener("DOMContentLoaded", () => {
  preferAgendaOnPhone(document.getElementById(CALENDAR_CONTAINER_ID));
});

document.body.addEventListener("htmx:afterSwap", (event) => {
  if (event.detail.target.id === CALENDAR_CONTAINER_ID) {
    preferAgendaOnPhone(event.detail.target);
  }
});

// Track when we're intentionally switching views
let viewSwitchPending = false;

document.body.addEventListener("eventsViewChanged", () => {
  viewSwitchPending = true;
});

// In calendar mode, intercept auto-refresh triggers and refetch instead of
// reloading. Requests from buttons/links targeting #events are allowed through.
document.body.addEventListener("htmx:beforeRequest", (event) => {
  const target = event.detail.target;
  if (target && target.id === CALENDAR_CONTAINER_ID) {
    const calendarContainer = document.querySelector(".fullcalendar-container");
    if (calendarContainer && window.Alpine) {
      const elt = event.detail.elt;

      // If the request originates from the container div itself (auto-refresh),
      // block it and refetch calendar events instead - unless it's a view switch
      if (elt.id === target.id) {
        if (viewSwitchPending) {
          viewSwitchPending = false;
          return; // Allow view mode switch through
        }

        // Block auto-refresh and refetch calendar instead
        const alpineData = Alpine.$data(calendarContainer);
        if (alpineData && alpineData.calendar) {
          event.preventDefault();
          alpineData.calendar.refetchEvents();
        }
      }
    }
  }
});

// A repeating event shows its rule in words when hovered
function markRepeats(info) {
  const repeats = (info.event.extendedProps || {}).repeats;
  if (repeats) {
    info.el.title = `${info.event.title} · ${repeats}`;
  }
}

// The views drawn as the month grid is: the month, and the home page's week
const MONTH_GRIDS = ["dayGridMonth", "homeWeek"];

// A task's box is an element of its own, so a click on it can be told
// from a click on the rest of the chip: the box marks the task done, the
// chip opens it. It goes where the dot would be in the agenda, and before
// the title everywhere else.
function addTaskBox(info) {
  if ((info.event.extendedProps || {}).kind !== "task") {
    return;
  }
  const host =
    info.el.querySelector(".fc-list-event-graphic") ||
    info.el.querySelector(".fc-event-title");
  if (!host || host.querySelector(".fc-task-box")) {
    return;
  }
  const box = document.createElement("span");
  box.className = "fc-task-box";
  box.setAttribute("role", "button");
  box.setAttribute("aria-label", `Mark "${info.event.title}" done`);
  box.title = "Mark done";
  host.prepend(box);
  // An overdue task gathered on today (the home page) is dated after its
  // box, or in the agenda, where the box has a column, before its title
  const due = info.event.extendedProps.due_label;
  if (due) {
    const label = document.createElement("span");
    label.className = "fc-task-due";
    label.textContent = due;
    const title = info.el.querySelector(".fc-list-event-title a");
    if (title) {
      title.prepend(label);
    } else {
      box.after(label);
    }
  }
}

// In the month grid a chip's title stops at two lines (app-calendar.css).
// A timed entry's time goes inside its title, after a task's box, so the
// two are cut together as one run of text, and a title cut short is read
// whole on hover.
function fitMonthChip(info) {
  if (!MONTH_GRIDS.includes(info.view.type)) {
    return;
  }
  if (!info.el.title) {
    info.el.title = info.event.title;
  }
  const time = info.el.querySelector(".fc-event-time");
  const title = info.el.querySelector(".fc-event-title");
  if (!time || !title || !info.el.classList.contains("fc-daygrid-dot-event")) {
    return;
  }
  const box = title.querySelector(".fc-task-box");
  if (box) {
    box.after(time);
  } else {
    title.prepend(time);
  }
}

// Where an entry stands in its day, for the calendar's order: the events
// first, then the tasks, led by any overdue ones the home page's card
// gathers on today. FullCalendar hands its order function the entry with
// its extended props, by version either under extendedProps or spread
// onto it.
function entryRank(entry) {
  const props = entry.extendedProps || entry;
  if (props.kind !== "task") {
    return 0;
  }
  return props.overdue ? 1 : 2;
}

function onEventMount(info) {
  markRepeats(info);
  addTaskBox(info);
  fitMonthChip(info);
}

document.addEventListener("alpine:init", () => {
  // Options, all optional:
  //   apiUrl — the feed (default: the calendar's own)
  //   week   — the home page's calendar card: one week of the month grid
  //            (the agenda on a phone), stepped by the card's own heading
  // The grid is built in the x-ref "grid" when there is one (the home
  // card, whose heading is outside it), else in the component's own
  // element.
  Alpine.data("eventsCalendar", (opts = {}) => ({
    calendar: null,
    apiUrl: opts.apiUrl || "/calendar/api/",
    addUrl: "/calendar/add",
    week: Boolean(opts.week),
    weekRange: "",
    isCurrentWeek: true,
    menuOpen: false,
    menuButton: null,
    viewsOpen: false,
    viewsButton: null,
    // the views the dropdown offers, in its order, with their names
    viewChoices: [
      ["multiMonthRolling", "Year"],
      ["dayGridMonth", "Month"],
      ["timeGridWeek", "Week"],
      ["timeGridDay", "Day"],
      ["listRolling", "Agenda"],
    ],
    currentView: "",
    // the overlays toggled from the toolbar, read from the page's markup
    showTasks: false,
    showKosmos: false,
    kosmosConnected: false,
    // the phone's month: the day chosen (YYYY-MM-DD), its heading, and
    // what it holds, as the list under the grid shows them
    selectedDate: "",
    dayHeading: "",
    dayEntries: [],

    init() {
      const data = this.$el.dataset;
      this.showTasks = data.showTasks === "true";
      this.showKosmos = data.showKosmos === "true";
      this.kosmosConnected = data.kosmosConnected === "true";
      // The menus close on a click anywhere else, on Escape, and on a
      // choice from them (a link; a checkbox row keeps it open for the next)
      this._closeOnOutsideClick = (event) => {
        if (
          this.menuOpen &&
          !this.$refs.menu.contains(event.target) &&
          !(this.menuButton && this.menuButton.contains(event.target))
        ) {
          this.closeMenu();
        }
        if (
          this.viewsOpen &&
          !this.$refs.views.contains(event.target) &&
          !(this.viewsButton && this.viewsButton.contains(event.target))
        ) {
          this.closeViews();
        }
      };
      this._closeOnEscape = (event) => {
        if (event.key !== "Escape") {
          return;
        }
        if (this.menuOpen) {
          this.closeMenu();
          this.menuButton?.focus();
        }
        if (this.viewsOpen) {
          this.closeViews();
          this.viewsButton?.focus();
        }
      };
      document.addEventListener("click", this._closeOnOutsideClick);
      document.addEventListener("keydown", this._closeOnEscape);
    },

    destroy() {
      document.removeEventListener("click", this._closeOnOutsideClick);
      document.removeEventListener("keydown", this._closeOnEscape);
    },

    openAdd() {
      // from the phone's month, the new event is on the chosen day
      const query =
        this.currentView === "phoneMonth" && this.selectedDate
          ? `?date=${this.selectedDate}`
          : "";
      htmx.ajax("GET", this.addUrl + query, {
        target: "#htmx-modal-container",
        swap: "innerHTML",
      });
    },

    toggleMenu(button) {
      if (this.menuOpen) {
        this.closeMenu();
        return;
      }
      this.closeViews();
      this.menuButton = button;
      this.menuOpen = true;
      button.classList.add("fc-button-active");
      this.$nextTick(() => this.positionMenu(this.$refs.menu, button));
    },

    // The views as a dropdown behind one button that names the view open
    toggleViews(button) {
      if (this.viewsOpen) {
        this.closeViews();
        return;
      }
      this.closeMenu();
      this.viewsButton = button;
      this.viewsOpen = true;
      this.$nextTick(() => this.positionMenu(this.$refs.views, button));
    },

    closeViews() {
      if (!this.$refs.views) {
        return;
      }
      this.viewsOpen = false;
      this.resetMenu(this.$refs.views);
    },

    chooseView(view) {
      this.closeViews();
      this.calendar.changeView(view);
      this.viewsButton?.focus();
    },

    // The views button reads the open view's name and a chevron
    labelViews(viewType) {
      this.currentView = viewType;
      const button = this.$el.querySelector(".fc-views-button");
      const choice = this.viewChoices.find(([type]) => type === viewType);
      if (button && choice) {
        button.textContent = choice[1];
      }
    },

    // Tasks and Kosmos are toggled from their own toolbar buttons, lit
    // while shown; the grid refetches on the eventsChanged the post sends
    toggleOverlay(kind, button) {
      const key = kind === "tasks" ? "showTasks" : "showKosmos";
      const state = this[key] ? "off" : "on";
      htmx
        .ajax("POST", `/calendar/${kind}/${state}`, {
          source: this.$el,
          swap: "none",
        })
        .then(() => {
          this[key] = state === "on";
          this.markOverlays();
        });
      button.blur();
    },

    markOverlays() {
      const mark = (selector, on) => {
        const button = this.$el.querySelector(selector);
        if (button) {
          button.classList.toggle("fc-button-active", on);
          button.setAttribute("aria-pressed", on ? "true" : "false");
        }
      };
      mark(".fc-tasks-button", this.showTasks);
      mark(".fc-kosmos-button", this.showKosmos);
    },

    closeMenu() {
      if (!this.$refs.menu) {
        return;
      }
      this.menuOpen = false;
      this.menuButton?.classList.remove("fc-button-active");
      this.resetMenu(this.$refs.menu);
    },

    resetMenu(menu) {
      menu.classList.remove("show");
      menu.style.display = "";
      menu.style.position = "";
      menu.style.top = "";
      menu.style.left = "";
      menu.style.right = "";
    },

    // Fixed under the button, as the site's dropdowns are: its left edge
    // on the button's, or its right edge on the button's where the
    // viewport's edge is near (a phone)
    positionMenu(menu, button) {
      const rect = button.getBoundingClientRect();
      menu.classList.add("show");
      // shown here, not left to x-show's own turn, so the width is real
      menu.style.display = "block";
      menu.style.position = "fixed";
      menu.style.right = "auto";
      const width = menu.offsetWidth;
      // above the button where there is no room below it (a phone's
      // tools are a bar at the foot of the screen)
      const below = rect.bottom + 4;
      menu.style.top =
        below + menu.offsetHeight > window.innerHeight - 8
          ? `${Math.max(8, rect.top - 4 - menu.offsetHeight)}px`
          : `${below}px`;
      const left =
        rect.left + width > window.innerWidth - 8 ? rect.right - width : rect.left;
      menu.style.left = `${Math.max(8, left)}px`;
    },

    closeMenuOnChoice(event) {
      if (event.target.closest("a")) {
        this.closeMenu();
      }
    },

    initCalendar() {
      const calendarEl = this.$refs.grid || this.$el;
      // Never build twice into one element (FullCalendar marks it "fc")
      if (calendarEl.classList.contains("fc")) {
        return;
      }
      const phone = onPhone();

      this.calendar = new FullCalendar.Calendar(calendarEl, {
        ...this.calendarOptions(phone),
        ...(this.week ? this.weekOptions(phone) : {}),
      });

      this.calendar.render();
      this.markOverlays();
      if (phone && !this.week) {
        this.turnMonthsBySwipe(calendarEl);
      }

      // Listen for filter changes to refresh calendar
      document.body.addEventListener("eventsChanged", () => {
        this.calendar.refetchEvents();
      });
      // A task edited from the grid re-draws the tasks on it
      document.body.addEventListener("tasksChanged", () => {
        this.calendar.refetchEvents();
      });
    },

    // On a phone a swipe across the month's grid turns the month: to the
    // left for the next, to the right for the one before. It is a swipe
    // when one finger travels well across and little up or down, and
    // quickly, so a scroll of the page, a tap on a day and the long press
    // that picks an entry up are all left as they were. The grid alone
    // takes it (app-calendar.css leaves the sideways pan to the page
    // here); the agenda, a list that scrolls, does not.
    turnMonthsBySwipe(calendarEl) {
      const FAR = 48;
      const QUICK = 600;
      let from = null;
      calendarEl.addEventListener(
        "touchstart",
        (event) => {
          const onGrid =
            this.calendar.view.type === "phoneMonth" &&
            event.touches.length === 1 &&
            event.target.closest(".fc-daygrid");
          const touch = event.touches[0];
          from = onGrid ? { x: touch.clientX, y: touch.clientY, at: Date.now() } : null;
        },
        { passive: true },
      );
      calendarEl.addEventListener("touchcancel", () => (from = null), { passive: true });
      calendarEl.addEventListener(
        "touchend",
        (event) => {
          const start = from;
          from = null;
          if (!start || event.changedTouches.length !== 1 || event.touches.length) {
            return;
          }
          const touch = event.changedTouches[0];
          const across = touch.clientX - start.x;
          const down = touch.clientY - start.y;
          if (
            Date.now() - start.at > QUICK ||
            Math.abs(across) < FAR ||
            Math.abs(across) < 2 * Math.abs(down)
          ) {
            return;
          }
          this.slideMonth(calendarEl, across < 0);
        },
        { passive: true },
      );
    },

    // The month turned by a swipe is seen to go: the grid slides off the
    // way the finger went, fading, and the next month's comes in from the
    // other side. Brief, so a run of swipes is not held up, and a swipe
    // made while one is still turning waits for nothing: it is dropped.
    // Where the device asks for less motion the month just changes.
    slideMonth(calendarEl, forward) {
      const turn = () => (forward ? this.calendar.next() : this.calendar.prev());
      const grid = calendarEl.querySelector(".fc-view-harness");
      const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      if (!grid || !grid.animate || still) {
        turn();
        return;
      }
      if (this.turning) {
        return;
      }
      this.turning = true;
      calendarEl.classList.add("fc-turning");
      const off = forward ? "-30%" : "30%";
      const on = forward ? "30%" : "-30%";
      const done = () => {
        this.turning = false;
        calendarEl.classList.remove("fc-turning");
      };
      const out = grid.animate(
        [
          { transform: "translateX(0)", opacity: 1 },
          { transform: `translateX(${off})`, opacity: 0 },
        ],
        { duration: 120, easing: "ease-in", fill: "forwards" },
      );
      out.finished
        .then(() => {
          turn();
          out.cancel();
          return grid.animate(
            [
              { transform: `translateX(${on})`, opacity: 0 },
              { transform: "translateX(0)", opacity: 1 },
            ],
            { duration: 180, easing: "ease-out" },
          ).finished;
        })
        .then(done, done);
    },

    // The home page's calendar card over the calendar's own options: a
    // week of the month grid, Sunday first (the agenda on a phone), with
    // no toolbar (the card's heading steps it) and the heading's span kept
    // in step. A day's number opens the calendar on that day, and a day
    // shows five rows before the rest fold into "+N more".
    weekOptions(phone) {
      return {
        initialView: phone ? "homeAgenda" : "homeWeek",
        initialDate: undefined,
        headerToolbar: false,
        dayMaxEvents: false,
        dayMaxEventRows: 5,
        views: {
          homeWeek: {
            type: "dayGrid",
            duration: { weeks: 1 },
            dayHeaderFormat: { weekday: "short" },
            // one row of days carries no numbers of its own; this puts
            // the month view's back
            dayCellContent: (arg) => String(arg.date.getDate()),
          },
          homeAgenda: {
            type: "list",
            duration: { weeks: 1 },
            listDayFormat: { weekday: "short", month: "short", day: "numeric" },
            listDaySideFormat: false,
            displayEventEnd: false,
            eventTimeFormat: {
              hour: "numeric",
              minute: "2-digit",
              omitZeroMinute: true,
              meridiem: "short",
            },
            noEventsContent: "Nothing on the calendar this week.",
          },
        },
        navLinkDayClick: (date) => {
          window.location.href = `/calendar/?date=${this.formatDate(date)}`;
        },
        // the view is the card's, not a choice to carry to the calendar
        datesSet: (info) => this.setWeekHeading(info),
        windowResize: undefined,
      };
    },

    // The card's span (Oct 11 – 17, Oct 25 – Nov 1, the year when it is
    // not this one) and whether the week holds today, for This Week
    setWeekHeading(info) {
      const first = info.view.currentStart;
      const last = new Date(info.view.currentEnd);
      last.setDate(last.getDate() - 1);
      const month = (date) => date.toLocaleString("en-US", { month: "short" });
      let range = `${month(first)} ${first.getDate()} – `;
      range +=
        last.getMonth() === first.getMonth()
          ? `${last.getDate()}`
          : `${month(last)} ${last.getDate()}`;
      const year = new Date().getFullYear();
      if (first.getFullYear() !== year || last.getFullYear() !== year) {
        range += `, ${last.getFullYear()}`;
      }
      this.weekRange = range;
      const now = new Date();
      this.isCurrentWeek =
        now >= info.view.currentStart && now < info.view.currentEnd;
    },

    calendarOptions(phone) {
      return {
        // Core settings. A phone opens the month's agenda with a toolbar
        // pared to navigation; wider screens get the full set of views,
        // the agenda among them.
        initialView: phone ? this.savedPhoneView() : this.savedView(),
        ...(requestedDate() ? { initialDate: requestedDate() } : {}),
        // The calendar's own tools ride the toolbar: Add beside the
        // navigation, and the menu (the overlays, Filter, the list view)
        // behind a sliders button before the views. Both are drawn by
        // FullCalendar and iconed in CSS.
        // On a wider screen Tasks and Kosmos (when connected) stand as
        // toggles of their own, and the views sit behind one dropdown; on
        // a phone the toggles stay in the menu, and one button turns
        // between the agenda and the month. There the tools are a bar across the foot of the
        // screen, as the task list's are (app-calendar.css), and the span
        // in view is named in the bar across the top, where another page
        // names its folder.
        headerToolbar: phone
          ? { left: "prev,next today", center: "", right: "mode menu add" }
          : {
              left: "prev,next today add",
              center: "title",
              right: `${this.kosmosConnected ? "tasks,kosmos" : "tasks"} menu views`,
            },
        customButtons: {
          add: {
            text: "",
            hint: "Add Event",
            click: () => this.openAdd(),
          },
          menu: {
            text: "",
            hint: "Show…",
            click: (event, button) => this.toggleMenu(button),
          },
          tasks: {
            text: "",
            hint: "Show tasks",
            click: (event, button) => this.toggleOverlay("tasks", button),
          },
          kosmos: {
            text: "",
            hint: "Show Kosmos events",
            click: (event, button) => this.toggleOverlay("kosmos", button),
          },
          views: {
            text: "",
            hint: "View",
            click: (event, button) => this.toggleViews(button),
          },
          mode: {
            text: "",
            hint: "Month or agenda",
            click: () => this.turnPhoneView(),
          },
        },
        noEventsContent: "No events",

        // The year view: the next twelve months as mini months, three
        // across, from the month in view rather than from January, so in
        // October it looks a year ahead rather than mostly back. Its cells
        // are small, so fewer events show before a day collapses to "+N
        // more".
        views: {
          multiMonthRolling: {
            type: "multiMonth",
            duration: { months: 12 },
            dateAlignment: "month",
            buttonText: "Year",
            dayMaxEvents: 2,
          },
          // Month scrolls with the page, where FullCalendar would pin its
          // weekday row to the window's top with nothing behind it
          dayGridMonth: {
            stickyHeaderDates: false,
          },
          // The agenda (the phone's only view, a choice on wider screens):
          // the month ahead from the day in view, so it opens on today and
          // runs forward rather than opening on the calendar month's first
          // event; prev and next step a month. A compact day heading, and
          // start times only, abbreviated where they can be ("7am",
          // "7:30am"), so the title keeps most of the row
          listRolling: {
            type: "list",
            duration: { months: 1 },
            // a month's duration aligns to the month unless told otherwise
            dateAlignment: "day",
            buttonText: "Agenda",
            // the span's title ("October – November 2026") is cut to fit
            // a phone's toolbar
            ...(phone ? { titleFormat: { month: "short", year: "numeric" } } : {}),
            listDayFormat: { weekday: "short", month: "short", day: "numeric" },
            listDaySideFormat: false,
            displayEventEnd: false,
            eventTimeFormat: {
              hour: "numeric",
              minute: "2-digit",
              omitZeroMinute: true,
              meridiem: "short",
            },
            // The last day of a timed event that runs over several days
            // would read "12am" (that day's share starts at midnight); it
            // reads "until 3pm" instead
            eventDidMount: (info) => {
              onEventMount(info);
              if (info.isStart || !info.isEnd || info.event.allDay) {
                return;
              }
              const cell = info.el.querySelector(".fc-list-event-time");
              if (cell && info.event.end) {
                const end = info.view.calendar.formatDate(info.event.end, {
                  hour: "numeric",
                  minute: "2-digit",
                  omitZeroMinute: true,
                  meridiem: "short",
                });
                cell.textContent = `until ${end}`;
              }
            },
          },
          // The phone's month: the month grid with nothing drawn in its
          // days but a dot (markDays), a letter for each weekday, and no
          // sixth row unless the month runs to one. A tap on a day
          // chooses it rather than opening it.
          phoneMonth: {
            type: "dayGridMonth",
            eventDisplay: "none",
            fixedWeekCount: false,
            navLinks: false,
            stickyHeaderDates: false,
            dayHeaderFormat: { weekday: "narrow" },
            titleFormat: { month: "long", year: "numeric" },
          },
        },

        // Every other view: the repeat tooltip and a task's box (the
        // agenda sets its own, above)
        eventDidMount: onEventMount,

        // Event source - JSON API
        events: {
          url: this.apiUrl,
          method: "GET",
          failure: function () {
            console.error("Failed to load events");
          },
        },

        // A day's events come before its tasks, then FullCalendar's own
        // order within each (by start, longest first, all-day first, by
        // title)
        eventOrder: [
          (a, b) => entryRank(a) - entryRank(b),
          "start",
          "-duration",
          "allDay",
          "title",
        ],

        // Drag and drop
        editable: true,
        eventStartEditable: true,
        eventDurationEditable: true,

        // Event handlers
        eventClick: (info) => this.handleEventClick(info),
        eventDrop: (info) => this.handleEventDrop(info),
        eventResize: (info) => this.handleEventResize(info),
        dateClick: (info) =>
          info.view.type === "phoneMonth"
            ? this.chooseDay(this.formatDate(info.date))
            : this.handleDateClick(info),
        // the phone's month re-reads its days whenever the entries change
        eventsSet: () => this.readDays(),

        // All-day entries carry a class of their own, so the agenda can
        // leave their dot off (a dot marks a timed entry, as on the grid)
        eventClassNames: (arg) => (arg.event.allDay ? ["fc-event-all-day"] : []),

        // Display settings
        nowIndicator: true,
        dayMaxEvents: true,
        navLinks: true,

        // Responsive
        height: "auto",

        // Week/Day views cap the grid to the viewport so the wheel scrolls
        // FullCalendar's internal scroller (sticky day headers) instead of
        // the whole page; month keeps auto height. datesSet also fires on
        // every view switch, so it doubles as the persistence hook.
        datesSet: (info) => {
          this.applyViewHeight(info.view.type);
          this.labelViews(info.view.type);
          if (phone) {
            const name = document.querySelector(".drawer-page-name .drawer-fab-label");
            if (name) {
              name.textContent = info.view.title;
            }
          }
          // A phone's choice of view is its own, not the desktop's
          if (phone) {
            localStorage.setItem("calendar-view-phone", info.view.type);
            this.$el
              .querySelector(".fc-mode-button")
              ?.classList.toggle("fc-mode-month", info.view.type === "phoneMonth");
            this.keepDayInView(info.view);
          } else {
            localStorage.setItem("calendar-view", info.view.type);
          }
        },
        windowResize: () => this.applyViewHeight(this.calendar.view.type),

        themeSystem: "standard",
      };
    },

    savedView() {
      // Reopen in the last-used view (year/month/week/day/agenda). Validate against
      // the real view names so a stale or hand-edited value can't break the
      // render.
      const saved = localStorage.getItem("calendar-view");
      const valid = [
        "multiMonthRolling",
        "dayGridMonth",
        "timeGridWeek",
        "timeGridDay",
        "listRolling",
      ];
      // The agenda was listMonth before it rolled from the day in view
      if (saved === "listMonth") {
        return "listRolling";
      }
      return valid.includes(saved) ? saved : "dayGridMonth";
    },

    savedPhoneView() {
      const saved = localStorage.getItem("calendar-view-phone");
      return PHONE_VIEWS.includes(saved) ? saved : "listRolling";
    },

    turnPhoneView() {
      this.calendar.changeView(
        this.calendar.view.type === "phoneMonth" ? "listRolling" : "phoneMonth",
      );
    },

    // The phone's month always has a day chosen: the one it had while it
    // is still in the month shown, else today, else the month's first
    keepDayInView(view) {
      if (view.type !== "phoneMonth") {
        return;
      }
      const first = this.formatDate(view.currentStart);
      const end = this.formatDate(view.currentEnd);
      const inMonth = (day) => day >= first && day < end;
      if (!inMonth(this.selectedDate)) {
        const today = this.formatDate(new Date());
        this.selectedDate = inMonth(today) ? today : first;
      }
      this.readDays();
    },

    chooseDay(day) {
      this.selectedDate = day;
      this.readDays();
    },

    // The days an entry falls on, first to last. FullCalendar's end is
    // exclusive: an all-day entry's last day is the one before it, and a
    // timed one that ends at midnight does not reach into the next.
    entryDays(event) {
      const days = [];
      const day = new Date(event.start);
      day.setHours(0, 0, 0, 0);
      const last = new Date(event.end || event.start);
      if (event.end && (event.allDay || last.getHours() + last.getMinutes() === 0)) {
        last.setDate(last.getDate() - 1);
      }
      last.setHours(0, 0, 0, 0);
      do {
        days.push(this.formatDate(day));
        day.setDate(day.getDate() + 1);
      } while (day <= last && days.length < 400);
      return days;
    },

    // The phone's month, read from the entries: a mark on each day that
    // holds something (a dot, app-calendar.css), a ring on the chosen
    // day, and the chosen day's entries in the agenda's order for the
    // list below the grid
    readDays() {
      if (!this.calendar || this.calendar.view.type !== "phoneMonth") {
        return;
      }
      const held = new Set();
      const entries = [];
      const time = (date) =>
        this.calendar.formatDate(date, {
          hour: "numeric",
          minute: "2-digit",
          omitZeroMinute: true,
          meridiem: "short",
        });
      this.calendar.getEvents().forEach((event) => {
        const days = this.entryDays(event);
        days.forEach((day) => held.add(day));
        if (!days.includes(this.selectedDate)) {
          return;
        }
        const props = event.extendedProps || {};
        // as the agenda has it: the start on the day it starts, "until"
        // on the last day of one that runs over several, nothing between
        let label = "";
        if (!event.allDay) {
          if (days[0] === this.selectedDate) {
            label = time(event.start);
          } else if (days[days.length - 1] === this.selectedDate && event.end) {
            label = `until ${time(event.end)}`;
          }
        }
        entries.push({
          key: `${event.id}-${event.startStr}`,
          event,
          title: event.title,
          time: label,
          task: props.kind === "task",
          due: props.due_label || "",
          classes: [...event.classNames, label ? "" : "fc-event-all-day"].join(" "),
          rank: entryRank(event),
          start: event.start.getTime(),
        });
      });
      entries.sort(
        (a, b) =>
          a.rank - b.rank ||
          Boolean(a.time) - Boolean(b.time) ||
          a.start - b.start ||
          a.title.localeCompare(b.title),
      );
      this.dayEntries = entries;
      const [year, month, date] = this.selectedDate.split("-").map(Number);
      this.dayHeading = new Date(year, month - 1, date).toLocaleDateString("en-US", {
        weekday: "long",
        month: "long",
        day: "numeric",
      });
      this.$el.querySelectorAll(".fc-daygrid-day[data-date]").forEach((cell) => {
        cell.classList.toggle("fc-day-held", held.has(cell.dataset.date));
        cell.classList.toggle("fc-day-chosen", cell.dataset.date === this.selectedDate);
      });
    },

    // A tap on an entry in the chosen day's list: its box marks a task
    // done, the rest of the row opens it
    openDayEntry(entry, jsEvent) {
      this.openEntry(entry.event, jsEvent.target);
    },

    applyViewHeight(viewType) {
      let height = "auto";
      if (viewType.startsWith("timeGrid")) {
        // Fit the calendar between its natural page position and the bottom
        // of the viewport, so the time grid gets an internal scroller. The
        // card around it keeps its own padding and margin below, as on any
        // other page. Floor keeps it usable on short windows.
        const offsetTop =
          this.$el.getBoundingClientRect().top + window.scrollY;
        const card = this.$el.closest(".card");
        const below = card
          ? parseFloat(getComputedStyle(card).paddingBottom) +
            parseFloat(getComputedStyle(card).marginBottom)
          : 16;
        height = Math.max(480, window.innerHeight - offsetTop - below);
      }
      if (this.calendar.getOption("height") !== height) {
        this.calendar.setOption("height", height);
      }
    },

    handleEventClick(info) {
      info.jsEvent.preventDefault();
      info.jsEvent.stopPropagation();
      this.openEntry(info.event, info.jsEvent.target);
    },

    // Opens an entry, from the grid or from the chosen day's list; target
    // is what was clicked within it
    openEntry(event, target) {
      // Open the edit modal using HTMX; alpine-components.js opens the
      // modal when the content lands in the container. A task on the grid
      // opens the task form instead.
      const props = event.extendedProps || {};
      // A holiday is a date, not a record: nothing to open
      if (props.kind === "holiday") {
        return;
      }
      // A Kosmos event lives in Kosmos: it opens there, in a new tab
      if (props.kind === "kosmos") {
        if (props.url) {
          window.open(props.url, "_blank", "noopener");
        }
        return;
      }
      // A task's box marks it done; it leaves the grid, which shows only
      // open tasks, at once, and comes back if the server says no
      if (props.kind === "task" && target.closest(".fc-task-box")) {
        this.completeTask(event);
        return;
      }
      const url =
        props.kind === "task"
          ? `/tasks/${props.task_id}/form`
          : `/calendar/${event.id}/edit`;
      htmx.ajax("GET", url, {
        target: "#htmx-modal-container",
        swap: "innerHTML",
      });
    },

    completeTask(event) {
      const taskId = event.extendedProps.task_id;
      event.remove();
      fetch(`/tasks/${taskId}/done`, {
        method: "POST",
        headers: { "X-CSRFToken": this.getCsrfToken() },
      })
        .then((response) => {
          if (response.ok) {
            // the task list, where it is on the page, redraws too
            htmx.trigger(document.body, "tasksChanged");
          } else {
            this.calendar.refetchEvents();
          }
        })
        .catch(() => this.calendar.refetchEvents());
    },

    handleEventDrop(info) {
      // Reschedule event via quick-update endpoint
      this.quickUpdate(info.event.id, this.datesAndTimes(info.event), info);
    },

    handleEventResize(info) {
      // Update duration via quick-update endpoint
      this.quickUpdate(info.event.id, this.datesAndTimes(info.event), info);
    },

    datesAndTimes(event) {
      // The date, end date and times an event now has, as the server takes
      // them. FullCalendar's end is exclusive, so an all-day event's end
      // date is the day before its end; a one-day event has no end date.
      const date = this.formatDate(event.start);
      const updateData = { date, end_date: null, time_zone: this.browserZone() };

      if (event.allDay) {
        updateData.start_time = null;
        updateData.end_time = null;
        if (event.end) {
          const last = new Date(event.end);
          last.setDate(last.getDate() - 1);
          const lastDate = this.formatDate(last);
          if (lastDate > date) {
            updateData.end_date = lastDate;
          }
        }
      } else {
        updateData.start_time = this.formatTime(event.start);
        if (event.end) {
          updateData.end_time = this.formatTime(event.end);
          const endDate = this.formatDate(event.end);
          if (endDate > date) {
            updateData.end_date = endDate;
          }
        }
      }

      return updateData;
    },

    handleDateClick(info) {
      // Open add modal with pre-filled date. A click on a Week or Day time
      // slot carries its time too; info.dateStr is then a full date-time,
      // so the date and the start time are sent as separate values.
      let query = `date=${this.formatDate(info.date)}`;
      if (!info.allDay) {
        query += `&start_time=${this.formatTime(info.date).slice(0, 5)}`;
      }
      htmx.ajax("GET", `${this.addUrl}?${query}`, {
        target: "#htmx-modal-container",
        swap: "innerHTML",
      });
    },

    browserZone() {
      // The zone the dragged-to wall-clock times are in: the browser's
      try {
        return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
      } catch (e) {
        return null;
      }
    },

    formatDate(date) {
      // Format as YYYY-MM-DD
      const year = date.getFullYear();
      const month = String(date.getMonth() + 1).padStart(2, "0");
      const day = String(date.getDate()).padStart(2, "0");
      return `${year}-${month}-${day}`;
    },

    formatTime(date) {
      // Format as HH:MM:SS
      const hours = String(date.getHours()).padStart(2, "0");
      const minutes = String(date.getMinutes()).padStart(2, "0");
      const seconds = String(date.getSeconds()).padStart(2, "0");
      return `${hours}:${minutes}:${seconds}`;
    },

    quickUpdate(eventId, data, info) {
      const csrfToken = this.getCsrfToken();

      // A task dragged to another day keeps only its new date
      const props = info.event.extendedProps || {};
      if (props.kind === "task") {
        const form = new FormData();
        form.append("due_date", data.date);
        fetch(`/tasks/${props.task_id}/due-date`, {
          method: "POST",
          headers: { "X-CSRFToken": csrfToken },
          body: form,
        })
          .then((response) => {
            if (response.ok) {
              this.redrawMoved();
            } else {
              info.revert();
            }
          })
          .catch(() => info.revert());
        return;
      }

      fetch(`/calendar/${eventId}/quick-update`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify(data),
      })
        .then((response) => {
          if (response.ok) {
            this.redrawMoved();
          } else {
            // Revert on failure
            info.revert();
            console.error("Failed to update event");
          }
        })
        .catch((error) => {
          info.revert();
          console.error("Error updating event:", error);
        });
    },

    // A moved entry is redrawn from the feed: FullCalendar redraws a moved
    // chip's insides in place, which puts back what the mount hooks
    // arranged (a timed entry's time inside its title, in the month grid)
    redrawMoved() {
      this.calendar.refetchEvents();
    },

    getCsrfToken() {
      // Try to get from body hx-headers attribute
      const hxHeaders = document.body.getAttribute("hx-headers");
      if (hxHeaders) {
        try {
          const headers = JSON.parse(hxHeaders);
          if (headers["X-CSRFToken"]) {
            return headers["X-CSRFToken"];
          }
        } catch (e) {
          console.error("Failed to parse hx-headers", e);
        }
      }

      // Fallback to cookie
      const name = "csrftoken";
      const cookies = document.cookie.split(";");
      for (let cookie of cookies) {
        cookie = cookie.trim();
        if (cookie.startsWith(name + "=")) {
          return cookie.substring(name.length + 1);
        }
      }
      return "";
    },

    destroy() {
      if (this.calendar) {
        this.calendar.destroy();
      }
    },
  }));
});
