"""Set who has which phone number. Stored only in the local database.

python -m kyabola.family                     show the family
python -m kyabola.family Rohan +91XXXXXXXXXX give this number to Rohan (taken from anyone else who had it)
"""
import sys

from . import db, rules


def main(args):
    db.setup()
    with db.connect() as con:
        if len(args) == 2:
            phone = rules.normal_phone(args[1])
            if not phone:
                sys.exit("That is not a 10-digit Indian number.")
            person = con.execute("SELECT id FROM people WHERE name = ? COLLATE NOCASE", (args[0],)).fetchone()
            if not person:
                sys.exit("No such person.")
            con.execute("UPDATE people SET phone = NULL WHERE phone = ?", (phone,))
            con.execute("UPDATE people SET phone = ? WHERE id = ?", (phone, person["id"]))
        for p in con.execute("SELECT * FROM people"):
            print(f"{p['name']:8} {p['role']:7} {'number ending ' + p['phone'][-4:] if p['phone'] else 'no number yet'}")


if __name__ == "__main__":
    main(sys.argv[1:])
