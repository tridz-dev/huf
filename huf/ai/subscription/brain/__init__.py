"""Agent turns answered by a command-line model running on the user's own computer.

The user runs ``huf connect claude`` on their machine. It polls the site over outbound HTTPS, runs
the local ``claude`` with the user's own subscription login, and posts the answer back. No model
credential ever reaches the site.
"""
