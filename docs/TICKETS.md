# Tickets

Anyone signed in can report a problem or ask for something. Administrators triage the tickets. The team is told in
Slack, and each ticket can also become a subtask on the Asana Data Engineering Board (which is connected to Jira).
There is no email in this flow.

## Raising a ticket

The **Report a problem** button in the top bar opens the form on every page. It starts with the tool the person is
on, and a failed job on Admin > Reliability has a **Report** button that fills in the job, its tool and what the
Toolbox recorded. The person gives a one-line summary, what happened, the kind of ticket, and how much it affects
their work. The name comes from their account. The form lists what is sent with the ticket: the page, the failed
job if there is one, the browser name and version, and the time. Uploaded file contents are never attached.

A person can raise up to five tickets an hour (`TICKET_MAX_PER_HOUR`); after that the form asks them to add to a
ticket they already have.

## Priority

The reporter chooses one of four levels, worded by the scheme in use. The default, **B**, asks about impact on their
work: Urgent, High, Normal, Low. Scheme **A** is a severity ladder (P1 to P4) and scheme **C** asks when the person
needs it (Needed today, This week, This month, No rush). Set `TICKET_PRIORITY_SCHEME` to A, B or C and restart the
backend. A ticket stores a rank from 0 (most urgent) to 3, not the words, so switching scheme relabels every
existing ticket and nothing needs migrating.

Each level has two targets, in hours: a first reply and a fix. For Urgent they are 1 and 8, for High 4 and 24, for
Normal 8 and 72, and for Low 24 and 168. The queue shows the next deadline of every open ticket and marks overdue
ones. The targets are in `src/toolbox/tickets/config.py`.

An administrator can change the priority after reading the ticket. The queue then shows both: the new one and what
the reporter said.

## Following a ticket

**My tickets** in the top bar lists the person's own tickets. A dot and a coloured count show when the support team
has written since they last looked. Opening a ticket shows where it stands in plain words, the owner, the activity,
and a box to reply. A reply to a ticket marked "Waiting on reporter" puts it back in the queue. A closed ticket
takes no more comments: the person raises a new one and mentions it. Reporters see "The support team", never the
name of the administrator who acted.

## Triage

Admin > Tickets (administrators only; a manager does not get it) shows the open and overdue counts, then a queue
that can be filtered by status, priority, tool and a search of the title, the name or `TK-1052`. Opening a ticket
shows everything the reporter sent, including the browser, and lets the administrator set the status (New,
Triaged, In progress, Waiting on reporter, Resolved), the owner and the priority. The owner is a team from
`TICKET_OWNERS` (default Data team and Platform on-call) or an active administrator or manager. There are two
boxes under it: a reply the reporter sees, and an internal note only administrators see. Both are kept in the
activity. When Asana is set up, the ticket also shows an **Asana** row: a link to its task, or a **Send to Asana**
button when it has none.

## Slack

Tickets use a Slack incoming webhook: `TICKET_WEBHOOK_URL`, or `ALERT_WEBHOOK_URL` (the one the reliability alerts
use) when it is not set. A webhook posts to the channel it was created for, so use a separate webhook to give
tickets their own channel. With neither set, tickets are only kept in the Toolbox, the form and the Admin tab say
so, and nothing breaks.

A new ticket posts a card with the reporter, the priority, the type, the tool, the failed job or page, the start of
the description, and an **Open in Toolbox** button when `PUBLIC_BASE_URL` is set (the link opens the ticket: an
administrator lands on it in Admin > Tickets, anyone else sees their own). `@here` is added to the top priority
only (`TICKET_SLACK_HERE=0` turns it off). Status, owner and priority changes and a reporter's reply are posted
too (`TICKET_SLACK_STATUS=0` limits Slack to new tickets). Replies are not quoted in Slack, internal notes are never
posted, and text in a title cannot ping the channel.

A post never fails the request that caused it: it is sent from a worker thread with a three-second limit, and a
failure is only logged. If the webhook refuses the card layout, the post is retried as a line of text. Teams and
Discord webhooks (`ALERT_WEBHOOK_FORMAT`) get the plain line.

## Asana and Jira

A ticket can also be copied to Asana, where the Data Engineering Board is connected to Jira, so it reaches Jira the
way the rest of that board does. In Asana the tickets hang under the SDA Toolbox task, in a **Tickets** subtask
that has two subtasks of its own. **Fixes** takes the tickets of type Something is broken and Results look wrong.
**Features and requests** takes Data or access request, Idea or improvement and Question. Each ticket becomes a
subtask of one of those two, named like `TK-1051 · Gridded H2H times out`. Its notes hold the type, the priority,
the reporter's name, the tool, the page, the failed job id, a link back to the ticket in the Toolbox (when
`PUBLIC_BASE_URL` is set) and the description. The reporter's browser details, replies and internal notes are not
sent.

There are two ways to get a ticket there. Use one or the other for a given ticket, because doing both makes two
tasks.

### Automatically, from the Toolbox

Create a personal access token in Asana (in your Asana settings, under Apps, in the developer console). The
subtasks will show that token's owner as their creator, so a shared service account is better than a personal one
if your organisation allows it. Then set these in the `.env` file and restart the backend. The two task ids are the
last number in the address of the **Fixes** and **Features and requests** tasks in Asana.

`ASANA_TOKEN` is the token. `ASANA_FIXES_TASK` and `ASANA_FEATURES_TASK` are the two parent task ids; when only one
is set it is used for every ticket. `ASANA_AUTO` is on by default and makes the subtask when the ticket is raised;
set it to 0 to make subtasks only when an administrator presses **Send to Asana**. `ASANA_SYNC_STATUS` is on by
default; set it to 0 to leave the Asana task alone when the ticket changes afterwards. `ASANA_COMMENTS` is on by
default; set it to 0 to keep replies in the Toolbox (see "Replies" below).

Each subtask is assigned to `ASANA_ASSIGNEE`, which is `me` unless set: the owner of the token. With a shared service
account, set it to a person's email address or Asana user id instead, or to `none` to leave subtasks unassigned.
The due date is the day the ticket was raised plus `ASANA_DUE_BUFFER_HOURS` (24 by default) plus the fix target of
its priority in the scheme in use (Urgent 8 hours, High 24, Normal 72, Low 168), as a date in UTC. An Urgent ticket
is due after 32 hours and a Low one after 192. When an administrator changes the priority the due date is
recalculated from the day the ticket was raised.

The subtask is made under its parent and is never added to the board by hand. It inherits the Data Engineering
Board from its parent, which is what lets the Jira integration pick it up, and with it the board's fields. The
Toolbox fills four of them (`ASANA_FIELDS=0` turns that off). **Priority** is Critical, High, Medium or Low for the
four ticket priorities, and **Jira priority** is Highest, High, Medium or Low. **Jira start date** is the day the
ticket was raised. **Jira status** follows the ticket: Backlog when it is new, Selected for Development when
triaged, In Progress when in progress or waiting on the reporter, and Done when resolved. The fields are found by
name on the parent task, so no ids are needed, and one the board does not have (or an option that has been renamed)
is left empty and named in an internal note on the ticket. **Data Source** is left empty, because nothing in a
ticket says which kind of source it concerns. The names and mappings are constants at the top of
`src/toolbox/tickets/asana.py`.

The token lives in `.env` only. It is never written to a log or a note, never shown in the app and never sent
anywhere except Asana. Without `ASANA_TOKEN` and at least one parent task, nothing is sent and the Asana row does
not appear.

When a ticket is raised the subtask is made in the background, a few seconds later, so the person who raised it
never waits for Asana. The link then shows on the ticket for administrators, and the activity gets a note "Asana
task created". If Asana refuses, the ticket is unaffected and an internal note says why in plain words (the token
was refused, the parent task was not found, Asana is limiting requests, Asana could not be reached). **Send to
Asana** then tries again, and pressing it for a ticket that already has a task does nothing.

Resolving a ticket completes its Asana task, and reopening the ticket reopens the task. A change of status also moves
the Jira status field, and a change of priority moves the Priority, Jira priority and due date. Owner changes stay
in the Toolbox. It is one way: completing a task in Asana does not resolve the ticket (that would need an Asana
webhook pointing at the Toolbox). The sandbox blanks the token, so a test ticket never makes a task on the real board.

#### Replies

Every reply on a ticket is also posted as a comment on its Asana task, so the team can follow the conversation where
they already work. That covers the reporter's replies and the support team's. Each comment starts with who wrote it
and in which role, for example "Reply from Ada Obi (the reporter) on TK-1001 in the Toolbox:", then the reply. Asana
shows the owner of the token as the author of every comment, which is why the name is in the text. Only the words
of the reply go to Asana, never the reporter's browser details or email address.

Internal notes are never posted, because Asana is open to people who are not Toolbox administrators. Status,
owner and priority changes are not comments either (the status and priority already move the task's fields). A reply
sent before the task existed, for instance when `ASANA_AUTO` is 0 and nobody has pressed **Send to Asana** yet, is
posted on the task, in order, as soon as it is made. Comments are posted in the background like the rest, so a slow or
refused call never holds up the reply. If Asana refuses one, the reply is still saved and an internal note says why
(for example "Could not post a reply to the Asana task: Asana is limiting requests right now"). `ASANA_COMMENTS=0`
turns this off without affecting the task's other updates, and `ASANA_SYNC_STATUS=0` does not stop the comments.
A comment typed in Asana does not come back to the Toolbox, and the reporter never sees it: reply in the Toolbox.

### By hand, from Slack

With the Asana app added to your Slack workspace, a ticket's post can be turned into a task from the post's
message menu, with no setup in the Toolbox. Name it with the ticket number, put it on the Data Engineering Board,
then move it under **Fixes** or **Features and requests** (the task's menu in Asana can convert it to a subtask, or
drag it onto the parent). The Toolbox knows nothing about a task made this way: the ticket has no link and
resolving it does not complete the task. Do not use this for a ticket the Toolbox already sent.

### Check it once

Raise a test ticket on the live app (the sandbox does not send). The subtask should appear under the right parent
within a few seconds, and the ticket's Asana row should link to it. Whether it also reaches Jira depends on how the
board's Jira link is set up, which the Toolbox cannot see: a task two levels below the board may not sync. If it
does not, there are two ways round it. The first is Asana's own Jira Cloud feature: open the ticket's subtask in
Asana and use **Add Jira Issue**, which creates the Jira issue from the task (or links one that exists). That is a
button in Asana, pressed by a person on each task, and the Toolbox does not see the result. The second is to move
the **Fixes** and **Features and requests** tasks up to the board itself and change the two ids in `.env`, so the
board's own Jira link takes the tickets. Nothing else changes.

## Where tickets are kept

In the same database as the accounts, in `tickets` and `ticket_events`. `scripts/auth_postgres.sql` creates them
(the app also creates them at start-up when its database user may). The two columns that hold the Asana link,
`asana_gid` and `asana_url`, are added to an existing table the same way; if the app's database user may not alter
tables, run the script once. The sandbox keeps its own tickets, tagged `sandbox`, and has no webhook and no Asana
token, so a test ticket never reaches the support channel or the board. The sandbox's Slack and Asana settings are
blank by design.

## Not built yet

Attachments, email notifications, assigning or resolving from inside Slack, resolving a ticket by completing its
Asana task, and linking a ticket to an incident are not part of this. A ticket does keep the failed job's id, which is the link to its logs.
