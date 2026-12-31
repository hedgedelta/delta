"""India Infrastructure Intelligence: projects, companies, contracts and tenders in a PostgreSQL database of delta's own.

server.py   the database server (only for this computer) and connections
schema.sql  tables, indexes and views
names.py    which spellings are the same company; sector, state, role and money from text
store.py    saving: find or create, update, keep the history, never twice
sources.py  MoSPI's monthly reports, World Bank, BSE and NSE order filings
ask.py      searches and questions; everything is read from the database
screen.py   what is shown at delta(root)>>infra>>"""
