# Email texts (for review)

Generated from `layers/common/santa/notify.py` with `python scripts/gen_ses_templates.py --preview`.
Edit the wording in notify.py, then run `python scripts/gen_ses_templates.py` to update template.yaml.
`{{exchangeName}}`, `{{when}}` and `{{appUrl}}` are filled in when the email is sent.
Every email also has an HTML version with the same text and an "Open the app" button.

```text
draw_ready
Subject: Your Secret Santa assignment is ready ({{exchangeName}})

Your Secret Santa assignment is ready

Exchange: {{exchangeName}}

Open the app to see who you're buying for.

Open the app: {{appUrl}}

--
You get this email because you take part in a Secret Santa exchange. You can turn emails off in your profile in the app.
```

```text
assignment_changed
Subject: Your Secret Santa assignment changed ({{exchangeName}})

Your Secret Santa assignment changed

Exchange: {{exchangeName}}

Someone left the exchange, so your assignment was updated. Open the app to see it.

Open the app: {{appUrl}}

--
You get this email because you take part in a Secret Santa exchange. You can turn emails off in your profile in the app.
```

```text
consent_requested
Subject: Your answer is needed for the Secret Santa draw ({{exchangeName}})

Your answer is needed for the draw

Exchange: {{exchangeName}}

Your current restrictions are part of a set of constraints preventing a valid draw. Please review the proposed change and choose whether you agree.

Open the app: {{appUrl}}

--
You get this email because you take part in a Secret Santa exchange. You can turn emails off in your profile in the app.
```

```text
consent_reminder
Subject: Reminder: your answer is needed for the draw ({{exchangeName}})

Reminder: your answer is needed

Exchange: {{exchangeName}}

Your answer is needed to complete the draw. Please respond by {{when}}.

Open the app: {{appUrl}}

--
You get this email because you take part in a Secret Santa exchange. You can turn emails off in your profile in the app.
```

```text
registration_reminder
Subject: Secret Santa registration closes soon ({{exchangeName}})

Registration closes soon

Exchange: {{exchangeName}}

Registration closes {{when}}. Confirm your place and add your wishlist before then.

Open the app: {{appUrl}}

--
You get this email because you take part in a Secret Santa exchange. You can turn emails off in your profile in the app.
```

```text
draw_reminder
Subject: Start your Secret Santa draw ({{exchangeName}})

Time to start the draw

Exchange: {{exchangeName}}

Start the draw, or it will start automatically {{when}}.

Open the app: {{appUrl}}

--
You get this email because you take part in a Secret Santa exchange. You can turn emails off in your profile in the app.
```

```text
finalize_reminder
Subject: Secret Santa assignments lock soon ({{exchangeName}})

Assignments lock soon

Exchange: {{exchangeName}}

Assignments lock {{when}}. Withdraw before then if you can't take part.

Open the app: {{appUrl}}

--
You get this email because you take part in a Secret Santa exchange. You can turn emails off in your profile in the app.
```

```text
schedule_changed
Subject: Your Secret Santa exchange details changed ({{exchangeName}})

The exchange details changed

Exchange: {{exchangeName}}

The organizer updated the dates or the budget. Open the app to see the details.

Open the app: {{appUrl}}

--
You get this email because you take part in a Secret Santa exchange. You can turn emails off in your profile in the app.
```

```text
draw_finalized
Subject: Secret Santa assignments are final ({{exchangeName}})

Assignments are final

Exchange: {{exchangeName}}

The draw is locked. You can now buy your gift.

Open the app: {{appUrl}}

--
You get this email because you take part in a Secret Santa exchange. You can turn emails off in your profile in the app.
```

```text
exchange_reminder
Subject: Your Secret Santa gift exchange is coming up ({{exchangeName}})

Gift exchange coming up

Exchange: {{exchangeName}}

The gift exchange is {{when}}. Don't forget your gift!

Open the app: {{appUrl}}

--
You get this email because you take part in a Secret Santa exchange. You can turn emails off in your profile in the app.
```

```text
exchange_dismissed
Subject: Secret Santa exchange dismissed: do not buy or send gifts ({{exchangeName}})

Exchange dismissed

Exchange: {{exchangeName}}

This exchange ended without a valid draw. Do not buy or send gifts.

Open the app: {{appUrl}}

--
You get this email because you take part in a Secret Santa exchange. You can turn emails off in your profile in the app.
```

```text
exchange_cancelled
Subject: Secret Santa exchange cancelled: do not buy or send gifts ({{exchangeName}})

Exchange cancelled

Exchange: {{exchangeName}}

The organizer cancelled this exchange. Do not buy or send gifts.

Open the app: {{appUrl}}

--
You get this email because you take part in a Secret Santa exchange. You can turn emails off in your profile in the app.
```

```text
incident_reported
Subject: A Secret Santa participant reported an issue ({{exchangeName}})

A participant reported an issue

Exchange: {{exchangeName}}

Open the app to review the report.

Open the app: {{appUrl}}

--
You get this email because you take part in a Secret Santa exchange. You can turn emails off in your profile in the app.
```
