# Release {n} (planned {date})

Goes live:
{changes}

Way back: {back}
Last good state: {old}
New state: {new}

Before `ctl release go`
- [ ] the owner heard in plain words what goes live, and said yes
- [ ] the check is green on exactly this commit, and the build passes (BUILD in control.conf)
- [ ] the way back is written down and works today (an address, a tag, a version)
- [ ] known errors on the live product noted now, to tell old from new

After it is live
- [ ] {check}
- [ ] the changed thing itself, tried on the live product, not only that it answers
- [ ] errors: none that first appeared with this release
- [ ] the owner told: what went live, what was checked, how to take it back

Something is wrong: take it back first, then explain, then fix it as normal work.
