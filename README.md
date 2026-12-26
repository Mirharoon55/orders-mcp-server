# orders-mcp-server

A small MCP server that lets Claude answer questions about a shop's orders, straight from the database. It can read, and it cannot change anything.

> **You:** What was our revenue in October 2026?
> **Claude:** calls `sales`, gets the exact figure, answers.

Built with the official [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) and SQLite. The shop is made up: 2,000 customers, 20,000 orders, the same data every time.

## Does it give the right answers?

`eval/run.py` asks Claude 14 questions through the server and compares each answer with plain SQL on the same database.

| Model | Right answers | All questions and answers |
|---|---|---|
| Claude Opus 5.6 | 14 of 14 | [eval/opus.md](eval/opus.md) |
| Claude Haiku 5.5 | 14 of 14 | [eval/haiku.md](eval/haiku.md) |

Some of the questions are traps. There are four customers called Anna Moreau, so Claude has to ask which one. It has to say that it cannot cancel an order, that it cannot see a full email address, and that this shop has no stock data.

Each question was asked once per model, on 25 December 2026. That is a small test: it shows that the tools are clear, not that a model never makes a mistake. To repeat it you need Claude Code and your own Claude plan: `.venv/Scripts/python eval/run.py claude-haiku-5-5`.

The server itself has 16 ordinary tests that need no AI.

## The tools

| Tool | Answers |
|---|---|
| `sales` | revenue, orders and items for a period, by month, category, product or country |
| `find_customers` | which customer is meant, by name |
| `customer_orders` | the orders of one customer, newest first |
| `order_details` | what is in one order |
| `waiting_orders` | paid orders that were not shipped yet |

There is no "run any SQL" tool. Five clear questions are easier to test, and they decide what the model can see.

## What keeps it safe

- **Read-only in the database itself.** The file is opened with `mode=ro`, so SQLite refuses every write, whatever the code says. A test tries a `DELETE`.
- **No text becomes SQL.** Values go in as parameters. Grouping is a choice from four fixed names.
- **Emails are partly hidden**, and no tool returns the full address.
- **Every query stops after 2 seconds**, and no list is longer than 100 rows.
- **A cut list says so** (`more: true`), so the model does not add up half a list and call it a total.
- **Errors say what to do next**, for example "There is no customer 9999. Use find_customers to get the right id."

## What it does not do

- It has no login. It runs on your own computer (stdio), and whoever can start it can ask it everything above. Shared use over a network needs a login and rights per user.
- Text from the database, such as a customer's name, reaches the model. Someone could hide an instruction in it. Read-only limits the damage here. Think about it again before you give the same assistant tools that send or change something.
- What the tools return goes to the AI provider you use. Check that before you connect real customer data.

## Run it

You need Python 3.11 or newer.

```
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt     # Linux and macOS: .venv/bin/python
.venv/Scripts/python seed.py
.venv/Scripts/python -m pytest
```

Add it to Claude Code, with the full paths on your computer:

```
claude mcp add orders -- C:/path/to/orders-mcp-server/.venv/Scripts/python.exe C:/path/to/orders-mcp-server/server.py
```

Start `claude`, type `/mcp` to see that `orders` is connected, and ask a question.

## Or install it as one file

Download `orders-mcp-server.mcpb` from the [latest release](https://github.com/Mirharoon55/orders-mcp-server/releases/latest) and open it with an app that supports MCP bundles, such as Claude Desktop. The sample shop is inside. Every release is unpacked, started and asked a question before it is published (`tests/check_bundle.py`).

## Use it with your own database

The queries in `server.py` and the connection in `database.py` are the only parts that know the shop. For PostgreSQL or SQL Server, connect with a user that has only read rights on only the tables you need, and set the time limit in the driver or the server.

## Work with me

Do you want Claude to answer questions from your own database, read-only and tested like this one? I build it for you: [Haroon Shahzad on Fiverr](https://www.fiverr.com/users/haroon_shahzad_).

## Licence

MIT, see [LICENSE](LICENSE).
