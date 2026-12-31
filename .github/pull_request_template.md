## Summary

Briefly describe what this PR changes and why.

## Type of change

- [ ] Bug fix
- [ ] Feature / improvement
- [ ] Documentation
- [ ] Build / installer / rollback
- [ ] Licensing / repository hygiene

## Testing

List the exact checks you ran (and mark anything untested):

- [ ] `python -m unittest test_voice`
- [ ] `python -m unittest discover -s controls`
- [ ] `PYTHONPATH=standalone python -m unittest discover -s standalone`
- [ ] `PYTHONPATH=standalone python -m unittest discover -s duplex`
- [ ] Go overlay tests (if Go/native/duplex files changed)
- [ ] Shell syntax checks (`sh -n` / `bash -n`)
- [ ] Tested on Echo Dot 2 hardware (specify mode and whether reboot-tested)

## Security, Privacy & Licensing Checklist

- [ ] No credentials, tokens, pairing files, `state.json`, SSH keys, or device-specific IPs/hostnames included.
- [ ] No private audio recordings, transcripts, or unredacted diagnostic logs included.
- [ ] Existing upstream copyright notices and `native/NOTICE` remain intact.
- [ ] Any new third-party asset or model has its exact source and license documented.
- [ ] Docs updated if behavior, configuration, or install/rollback steps changed.
