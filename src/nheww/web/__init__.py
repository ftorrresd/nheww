"""The HTTP interface: the only way in. It says who is asking, checks what was sent and passes it
on; it holds no rules about money.

    app.py      the application: every address, and the files of the web app
    guard.py    what every request passes first: the device, its cookie, where it comes from
    account.py  logging in, the password, the devices
    conversa.py the messages: writing, reading back, and the live feed
    remembered.py  what nheww was asked to remember
    wire.py     the shape of what is sent and received, which the web app's types are made from
    server.py   the application on a port, inside `nheww run`
    static/     the web app as `make web` builds it from web/ (not in git)
"""
