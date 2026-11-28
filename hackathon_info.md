# The Dawn of Superintelligence | Kaya AI Grand Challenge (Edition 2)

> Compiled from Devpost on 2026-11-28.
> Sources: [Overview](https://kaya-ai-grand-challenge.devpost.com/) · [Dates](https://kaya-ai-grand-challenge.devpost.com/details/dates) · [Rules](https://kaya-ai-grand-challenge.devpost.com/rules) · [Resources](https://kaya-ai-grand-challenge.devpost.com/resources) · [Updates](https://kaya-ai-grand-challenge.devpost.com/updates) (no announcements yet)

---

## At a glance

| Item | Detail |
|---|---|
| Organizer | Kaya AI, an AI supply chain platform for construction (named a Top AI-Driven AEC Solution 2026 by BuiltWorlds) |
| Theme | Build an agent that **Amber**, Kaya's procurement agent, can rely on |
| Who can enter | Students from IITs and colleges across India, plus working professionals |
| Divisions | **Students** and **Professionals**: same tracks and criteria, ranked separately |
| Team size | 2 to 4 members (no solo entries) |
| Prizes | $3,000 total: **$1,500 cash** to the winning team in each division, plus tickets to The Chainsmokers live in Mumbai (Dec 18, 2026) |
| Round 1 deadline | **Sunday, Dec 6, 2026, 11:45 PM IST** |
| Contact | hackathon@usekaya.ai · Discord: https://discord.gg/q9xtXfKS |

---

## Timeline (IST, GMT+5:30)

| Date | Event |
|---|---|
| Nov 9, 2026 | Registrations open, Round 1 starts, problem statements released (per Rules page) |
| Nov 30, 2026, 6:00 AM | Submission period opens (per Devpost schedule) |
| **Dec 6, 2026, 11:45 PM** | **Round 1 (Build) closes: submission deadline** |
| Dec 12, 2026 | Top 10 teams announced, Round 2 (Finals) starts |
| Dec 17, 2026 | Live finale in Mumbai: top 10 demo live, winners announced (Devpost lists 9:00 AM) |
| Dec 18, 2026 | Winners go to The Chainsmokers concert in Mumbai |

> Note: The Rules page says Round 1 started Nov 9, while the Devpost schedule shows submissions opening Nov 30. Either way, the deadline is Dec 6.

---

## Context: the problem space

Construction procurement is slow and error-prone. Teams compare dozens of bids by hand, chase suppliers for delivery dates, and check hundreds of product documents against specs. One missed bid exclusion or one late switchboard can cause weeks of delay and millions of dollars in cost, especially on data center builds.

**Amber** is Kaya's procurement agent. General contractors and data center owners use it across supply chain, procurement and last-mile delivery. Amber coordinates the work and hands each job to the best-suited specialist agent.

**Your task:** build one of those agents. It should be a product (clear job, clear user, output someone on a job site would act on tomorrow), not a standalone app and not a feature.

The three tracks map to what Amber needs to become "superintelligence for construction":
- **Track 01, AGI (breadth):** one general agent that takes any job and carries it through to the end
- **Track 02, Contextual Intelligence (awareness):** knowing what is happening on the physical site
- **Track 03, Vertical Agents (depth):** world-class specialists that Amber calls on

Each team picks **one** challenge. Your division depends on your team members, not on your challenge.

---

## 🧠 Track 01: Amber General Intelligence (AGI)

Build **Amber Computer**, a general-purpose agent for construction ("Devin, but for construction"). It takes a job in plain English, plans the steps, pulls context from any source, uses tools, and carries the work through over many steps and days. It should handle jobs it was never built for. You can build your own vertical agents, use mock ones, or model them on Track 03.

**Directions to explore**
- Handling the unexpected job it was never built for
- Finding the right context in scattered, messy sources, and noticing what is missing
- Planning work that takes weeks and adapting as things change
- Working with specialists: picking the right expertise, and handling specialists that are wrong or disagree
- Staying with the job over days, recovering from failures, resuming after a restart without repeating itself
- Knowing when to ask a person for sign-off

**What they're looking for:** an agent that handles more than one kind of job, is grounded in real construction work, shows good judgment, and leaves a clear trail a project manager can follow.

**Extra rules (the agent takes actions):**
- Asks a human before anything that can't be undone
- Logs every action and every specialist call
- Keeps its own record of each job's status so it can resume after a restart

### 1.1 Amber Computer: any job, end to end
- **Input:** a plain-English job (for example, "Chase every submittal more than a week late, update the log as vendors reply, and tell me which ones put the schedule at risk") plus access to the project's mailbox, files, schedule and tools.
- **Output:** the job done (emails sent, with approval where needed; records updated), a short report, and a log of every step.
- **Good looks like:** you can hand it a new kind of job without rebuilding it. It works out the steps itself, asks before irreversible actions, and shows where every decision came from.

### 1.2 The conductor: orchestrating specialist agents
- **Input:** a big goal (for example, "Get the 480 V switchgear package for Project Alpha ordered by 2027-03-15 within budget X") plus a set of specialist agents (your own, mock ones or Track 03 style), each described by what it takes in and returns.
- **Output:** the plan, which specialist handled each step, how outputs were checked and combined, and the final result.
- **Good looks like:** the right work goes to the right specialist, disagreements are caught rather than passed on, and a person can follow how the result was reached.

### 1.3 Work that takes days, not minutes
- **Input:** a multi-step job plus a stream of events over simulated days: late replies, slipping dates, missing documents, failing tool calls, and the agent being stopped and restarted.
- **Output:** the updated plan and actions taken at each point, plus the agent's saved state.
- **Good looks like:** it recovers from setbacks on its own where it can, never does the same thing twice (no duplicate emails or orders), resumes correctly after a restart, and leaves a followable trail.

---

## 📍 Track 02: Contextual Intelligence

Amber knows every PO, delivery, schedule and submittal, but it can't see the job site. This track joins what the site shows with what the systems know (hardware plus software). It succeeds Edition 1's Physical AI track.

**There is no fixed problem statement.** Find moments where people on site make calls without the context they need, then choose your own problem.

**Example situations (a starting point only)**
- The right chiller model is about to be installed on the 3rd floor, but it was meant for the 4th.
- A delivery is signed for at the gate, and only later is it found to be two items short.
- A warehouse lead can't find where material is stored.

**Directions to explore**
- Is this the right thing in the right place? Match what is in front of you with what was ordered, specified and drawn for that spot.
- What was decided? Capture decisions made out loud on site walks, calls and meetings.
- Where is it, and what is around it? Track materials, deliveries, crews, equipment, and what is planned for a spot.
- What should happen next? Turn what the site shows into an immediate action.

**What you work with:** a phone camera is enough. Smart glasses and other devices are optional. Use a self-built sample project (orders, delivery records, schedule, drawings or site plan, photos, recordings) or public datasets.

**Extra rules:**
- No tracking or recording of real people. Use synthetic voices, device IDs and driver IDs, and don't collect or infer the location or identity of real individuals.
- Show where every answer came from: the order line, drawing, record, or moment in a recording.
- When the agent can't match something, it flags it instead of guessing.

---

## 🧩 Track 03: Vertical Agents (Amber sub-agents)

Build a **suite of specialist agents** that procurement teams would actually use and pay for. Make the suite as complete as possible, with each specialist deep enough to be world class. The specialists should work together as one product, with each one's output feeding the next. Track 01 is breadth; this track is depth.

**Possible specialists (you can add your own)**
| Specialist | What it does |
|---|---|
| Bid leveling | Lines bids up on a common scope, catches hidden exclusions and conditions, recommends an award with reasons an estimator would trust |
| Schedule and delivery risk | Finds the late-equipment items that will really hold up the project, ranks them, suggests actions |
| Spec and submittal compliance | Marks each item as complies, deviates or missing, citing both documents |
| Product discovery | Finds true equivalents from other manufacturers when a product is late or unavailable, and explains the match or gap |
| Lead time prediction | Estimates realistic delivery ranges and explains what drives them |
| Vendor and subcontractor discovery | Widens the supplier pool using public information, ranking real companies with sources |
| Vendor pre-qualification | Builds an evidence-backed pass, flag or fail scorecard (licensing, safety, finances, legal) |
| Private deployment | Runs fully offline inside a private environment using locally served open-weight models; shows near-cloud accuracy, fast responses, one-command deployment (no hardware or credits provided) |

**Every specialist must:**
- Be callable by another agent (MCP server or API) and work on its own
- Take structured input and return structured output
- Cite sources for every answer (document, page, row, website)
- Give a confidence score and hand off to a human when unsure
- Never fabricate vendors, products, model numbers or sources (heavily penalized)
- Contain no built-in answers and work on unseen inputs
- Be easy to run (README, simple setup) and state the models used, rough cost and response time per run
- Use shared data formats across the suite

**What they're looking for:** correct answers on unseen problems with every finding traced to its source, broad workflow coverage without losing depth, clean hand-offs, and something a procurement manager would use tomorrow.

---

## ✅ What every entry must do (all tracks)

- Return **structured output** (for example JSON), not only free text
- Be **callable as an MCP server** so Amber can connect directly
- **Cite sources** for every answer (document, page, row, photo, recording, website)
- Give a **confidence score** with each answer and hand off to a human when unsure
- **Never make things up**: invented vendors, products, model numbers or sources are heavily penalized
- Be **easy to run**, with a README and simple setup
- **Name the AI models used**, with rough cost and response time per run

### Go deeper than an API call
Winners won't just wrap a chatbot around a prompt. Differentiators:
- **Long-running plans and memory:** tracking across days, recovering from failures, resuming after a restart
- **Tool use:** real tool interfaces, with every step logged
- **Multimodal understanding:** site speech, photos and video turned into structured records
- **Document understanding:** specs, drawings, bids, schedules and data sheets, beyond basic OCR
- **Forecasting:** honest ranges, not single guesses (lead times, arrivals)
- **Linking records:** matching the same item across systems that don't talk to each other

> Tip from organizers: read recent research papers and explore open-source models. The biggest edge often comes from a technique nobody else thought to apply.

---

## 📦 What to submit (Round 1, by Dec 6, 2026, 11:45 PM IST)

1. Your track and challenge (for Track 02, the problem you chose) and your division (Student or Professional)
2. A **code repository link** with a README covering setup and how to run the agent
3. A **demo video of up to 5 minutes** showing the agent solving a realistic example end to end
4. A **pitch deck of 8 to 10 slides**
5. Names and affiliations (college or company) of all team members

> ⚠️ Round 1 submissions without a working repo **and** a demo video are ineligible.

---

## ⚖️ Judging

**Round 1 (Build):** the Kaya team, together with Edition 1's winning teams, tries each agent on realistic examples for its challenge. The top 10 teams advance.

| Weight | Criterion | Question |
|---|---|---|
| **40%** | Accuracy | Does it get the job right on realistic examples? |
| **30%** | Customer value | Would a procurement manager or superintendent use it tomorrow, as a product? |
| **20%** | Trustworthiness | Sources cited, sensible confidence scores, nothing made up |
| **10%** | Build quality | Easy to run, cost and speed per run, code quality |

> An agent that says "not sure, check with a human" scores **better** than one that confidently gives a wrong answer.

**Round 2 (Finals):** the top 10 teams take their agents further, closer to how Amber works, and demo live at the Mumbai finale on Dec 17 before Kaya's CEO, Ojonimi Bako, and a judging panel (to be announced). The same criteria apply, with **extra weight on how much the agent improved during Round 2**. Round 2 tools and details go to the top 10 when they are announced.

Judges listed on Devpost: Kaya AI Team (hackathon@usekaya.ai).

---

## 📜 Rules and eligibility

- Open to students from IITs and colleges across India, and to working professionals
- Teams of 2 to 4. Each person can be on only one team.
- **Mixed teams** (students plus professionals) enter the **Professionals** division
- Members of Edition 1's top 10 finalist teams can't enter (they are Round 1 judges and organizers)
- One entry per team, in one challenge
- All work must be original and created during the hackathon period
- Any AI model, framework or language is allowed, as long as you name the models and report cost per run
- Public data is allowed but must be cited. **No confidential client data.** Explain how you built any dataset.
- Fabricated sources, vendors, products or model numbers are heavily penalized
- IP terms for entries will be shared before launch

---

## 🎁 Why participate

- 🏆 $1,500 cash for the winning team in each division
- 🎵 Winners in both divisions go to The Chainsmokers live in Mumbai (Dec 18)
- ✈️ Finalists get round-trip travel to Mumbai, hotels and an after-party
- 💼 Winners and top teams can interview for internships and full-time roles at Kaya AI (building product teams in India)
- 🧠 Present to Kaya's CEO and leadership

---

## 🛠️ Resources and support

- **Round 1:** use your own tools, any model, and public or self-prepared data
- **Mentor office hours** with the Kaya team during Round 1 (schedule linked from the Resources page)
- **Discord** (announcements, team formation, Q&A): https://discord.gg/q9xtXfKS
- **Email:** hackathon@usekaya.ai

### Inspiration prompts from the organizers
- How could one agent take a job it has never seen, work out the steps, and know exactly when to stop and ask?
- How could Amber split a big job across specialists and catch it when two of them disagree?
- How could an agent keep a plan on track when a vendor slips a date, a price changes, or a tool call fails?
- How could a site walk recording turn into updated delivery dates and action items, with nobody typing?
- How could a photo of a delivered generator be matched to its order line, its laydown area and the work that needs it?
- How could a worker point a phone at equipment and know straight away whether it belongs in that room?
- How could an agent compare eight bids with different scopes and exclusions and cite every number?
- How long will a transformer really take to arrive, and how sure can you be?

---

## Related (separate event)
Edition 1 was the [Kaya AI India Hackathon 2026](https://kaya-ai-iit-hackathon-2026.devpost.com/), a separate event with different tracks.
