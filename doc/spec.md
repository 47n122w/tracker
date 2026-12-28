# Tracker Specifications

## Context

I want to replace an existing personal habit tracker web app. The existing web app
backend is written in ruby and uses sqlite3 for its database. The schema for that
database is in pubpoints.schema. The backend runs as an executable reverse proxied
behind nginx. The database has over 3 years of daily history.

The existing web app has the following limitations:

1. The habits being tracked are hardcoded in the database schema as well as in the
   code in the fields named walk, exercise, read, language, and points_taken.

2. The target values are hardcoded in the ruby source code (the table named 'config'
   is not used.

3. The web user interface is also hardcoded to only support the above listed habits.

4. The web user interface is functional but ugly.

## Specifications

The web app should be single user: i.e. there is no need for supporting multiple
users.The app will be reverse proxied behind nginx, on my own server, and nginx
will handle authentication and authorization.

The app should allow me to track multiple habits. Habits are of 2 kinds:

1. positive habits
2. negative habits

There are different rules for the 2 types of habits, as described below.

### Positive habits

A positive habit is one that I want to do at least a minimal amount of. For example,
20 minutes of exercisee, 6000 steps of walking, one hour (60 minutes) of reading,
etc.

To configure a positive habit I want to specify the following:

1. A unit of measure (steps, minutes, pages, ...)
2. A target value (6000 steps, 60 minutes, 50 pages, ...)
3. An  allowed increment (a mmultiple of 500 steps, 10 minutes, ...)
4. The name of the habit (walk, workout, read, ...)
5. A maximum and minimum value for use in showing daily recommendations, as described
   below.

The target and minimal increment should be able to be modified after creation. The
backend database should track the history of the target value: this will be needed
for showing historical data.

### Negative habits

A negative habit is one that I want to do less of, or that I want to limit. For
example, 2000 calories (or less), 10 cigarettes (or less), etc.

The configuration of a negative habit should be identical to that for positive habits,
except that there should not be a minimum value for daily recommendations (or the
minimum can be automatically set to 0).

### User Interface

The user interface should be optimized for mobile devices running in chrome or blaze.

The user interface should provide 3 general functions:

1. Data entry: updating the values for any of the tracked habits.
2. Data display: showing current and historical data for the tracked habits, as
   well as recommended values that should be achieved for the current day.
3. Configuration: adding/removing or updating connfiguration of the tracked habits.

These should be displayed separately under different tabs.

#### Data entry

Data entry should be the primary part of the user interface. I.e., when opening the
web app the data entry form should be the first thing the user sees. There should be
a form that shows each tracked habit, its accumulated value for the current day,
its accumulated value for the past 7 days, and a field for setting an incremental
value. There should also be a field that shows what the new accumulated value will
be once the incremental value is applied.

The form should have a button to submit any changes. The incremental value
should be validated on the client side to ensure that it satisfies the allowed
increment. Negative values should be allowed in order to undo mistaken entries. The
values should also be validated on the server side. There should be a date entry
on the form to allow data entry for previous days, but it should always default to
the current day. There should be a button to clear any unsubmitted changes.

#### Data display

There should be a section showing each tracked habit for the preceding 8 days, including
today. That section should show a list of each tracked habit with small colored squares
displayed horizontally, with green, yellow, and red squares showing whether the target
was met, was close to being met, or was not met. So for positive habits: green =
met or exceeded, yellow = at least 80% was achieved, red = less than 80% achieved. For
negative habits: green = less than or equal to target, yellow = less than or equal to
120% of target, red = greater than 120% of target.

There should be a section showing recommendations for today's activity. The
recommendation is intended to tell the user how much has to be done in order to
maintain the weekly target (i.e. the daily target times 7). So for each tracked
habit, this section should show the weekly accumulation, together with how much
of that habit remains to be done to maintain the weekly target.

There should be a section that shows graphs of historical performance for each tracked
habit. Each graph should display 6 months of data. The data should include:

1. The actual value for each day as a small colored dot (green, yellow, red with the
meaning as described above).
2. A thin line showing rolling trailing 2 week mean.
3. A mostly transparent band showing range of +/- half standard deviation, also on
   a rolling trailing 2 week basis.
4. A thin line showing the target value. This must take into account any configuration
   changes to that target value.

#### Configuration

The configuration section should provide a form to configure the tracked habits, as
described earlier in this document,

## Implementation

The backend should be written in python, using whatever python libraries are needed,
and use sqlite3 for its database. It should run as a setsid background task. The
backend should be configurable (perhaps with command line flags) to specify:

1. database location
2. port that it should listen on
3. logfile directory.
4. logging verbosity (DEBUG, INFO, WARN, ERROR)
5. maybe others, depending on the implementation that you choose

The backend should listen on its assigned port for requests at /tracker. It should log
requests at a verbosity given by the logging verbosity configuration.

There should be scripts to start, stop, and restart the backend. One possible
implementation would be for the start script to write the pid of the started
process to a file tracker.pid that can then be used by the stop script. That's just
a suggestion.

The front end can use whatever javascript libraries or frameworks would be useful.

