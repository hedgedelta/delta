"""Number 31, HedgeDelta Research: who is linked to whom. Companies, people, investors, related parties, deals, projects, filings and news as one graph.

build.py   makes the graph from what delta has saved: data/research/graph.duckdb
net.py     a graph neural network that learns which links are usual, and finds likely links that nobody has filed
leads.py   money that goes round, insiders before news, trades between the same two sides, pledges under stress
reader.py  the local models of Ollama: they read filings and news, and answer questions from the graph
graph.py   the graph in memory: search, profiles, neighbours, everything between two names, price moves with their news
board.py   the reports companies file with BSE on their boards: who sits there, when they met, what they decided
ask.py     "Ask me anything": collects the evidence from the graph, and has the local model put it into words
figures.py a company in figures: price, results, debt, and its P/E against its own past
tone.py    is the news good or bad for a share, and did the price go the same way
forecast.py  where a share may stand in 5 to 150 days, tested on the years after those it learned from
globe.py   what moves with a company and what moves against it: the lines of the globe
lab/       your own predictors in Python, C, C++ and Rust: tested on the past, and simulated
job.py     the slow parts, each in a program of its own
screen.py  what the terminal shows, and opening the page
page.html  the page itself, made from ui/ (React, Tailwind): `npm install`, then `npm run build` in that folder
server.py  the screen in the browser, only on this computer
who.py     which spellings are the same person or firm"""
