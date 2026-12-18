[![Total alerts](https://img.shields.io/lgtm/alerts/g/Azure/sonic-platform-daemons.svg?logo=lgtm&logoWidth=18)](https://lgtm.com/projects/g/Azure/sonic-platform-daemons/alerts/)
[![Language grade: Python](https://img.shields.io/lgtm/grade/python/g/Azure/sonic-platform-daemons.svg?logo=lgtm&logoWidth=18)](https://lgtm.com/projects/g/Azure/sonic-platform-daemons/context:python)

# SONiC: Software for Open Networking in the Cloud

## sonic-platform-daemons

Daemons for controlling platform-specific functionality in SONiC

### xcvrd: CMIS startup adoption in STATE_DB

`TRANSCEIVER_STATUS_SW|<logical port>` has an optional field, `cmis_default_adopted_boot_id`.
Only `cmis_state=READY` and a marker equal to the current `/proc/sys/kernel/random/boot_id`
identify a default datapath verified at startup. xcvrd writes these fields together. A missing,
empty or previous-boot marker is not evidence of adoption. Consumers must still check the
selected lanes and must not treat `ConfigUndefined` as a successful host Apply.

Adoption requires a fresh EEPROM identity that matches the startup snapshot. Cold discovery
requires readable host RX output status and valid media TX output status on the selected lanes.
A silent peer can mute RX without preventing adoption. A cage removal, observed absence, later
insertion, identity change, cage-wide decommission or all-lane deinit clears the proof for its
adopted ports and restarts them. An insertion on the platform's first poll is a startup
announcement unless an absence or identity change was observed. A same-module reseat with
no such evidence cannot be detected. If a confirmed insertion has no readable xcvr API,
CMIS retries for up to 130 s, then logs it and skips CMIS without adoption proof.

An insertion into a previously empty cage or a module swap uses the normal CMIS path:
a matching `ConfigSuccess` stays active, but `ConfigUndefined` requires host initialization.
Deploy a compatible checker before or alongside xcvrd. A warm or fast downgrade to an older
xcvrd can reinitialize adopted ports: the module still reports `ConfigUndefined`. If hitless
rollback is required, backport and verify the change on the rollback image before rollout.
Otherwise drain the affected links and downgrade during maintenance.

# Contribution guide

All contributors must sign a contribution license agreement (CLA) before contributions can be accepted. This process is now automated via a GitHub bot when submitting new pull request. If the contributor has not yet signed a CLA, the bot will create a comment on the pull request containing a link to electronically sign the CLA.

### GitHub Workflow

We're following basic GitHub Flow. If you have no idea what we're talking about, check out [GitHub's official guide](https://guides.github.com/introduction/flow/). Note that merge is only performed by the repository maintainer.

Guide for performing commits:

* Isolate each commit to one component/bugfix/issue/feature
* Use a standard commit message format:

>     [component/folder touched]: Description intent of your changes
> 
>     [List of changes]
> 
>         Signed-off-by: Your Name your@email.com

For example:

>     swss-common: Stabilize the ConsumerTable
> 
>     * Fixing autoreconf
>     * Fixing unit-tests by adding checkers and initialize the DB before start
>     * Adding the ability to select from multiple channels
>     * Health-Monitor - The idea of the patch is that if something went wrong with the notification channel,
>       we will have the option to know about it (Query the LLEN table length).
> 
>       Signed-off-by: John Doe user@dev.null


* Each developer should fork this repository and [add the team as a Contributor](https://help.github.com/articles/adding-collaborators-to-a-personal-repository)
* Push your changes to your private fork and do "pull-request" to this repository
* Use a pull request to do code review
* Use issues to keep track of what is going on
