# security stack: review notes

PRs: #802, #796, #797, #798, #803. Format and statuses: see [README](README.md).


## #802 feat: security stack (open)

- No review comments.

## #796 docs(adr): 0044 Security Scanning and Version Pinning (open)

- No review comments.

## #797 ci(security): MegaLinter and Pulumi stub (open)

- No review comments.

## #798 ci(security): tool configs, pinning and comparison (open)

- **github-advanced-security** `.github/workflows/pulumi-bootstrap.yml:117`: ## zizmor (MegaLinter ACTION_ZIZMOR) / dangerous use of GitHub App tokens: app token inherits blanket installation permissions [Show more details](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/security/code-scanning/5533). Status: open
- **github-advanced-security** `.github/workflows/build.yml:219`: ## zizmor (MegaLinter ACTION_ZIZMOR) / runtime artifacts potentially vulnerable to a cache poisoning attack: enables caching by default [Show more details](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/security/code-scanning/5522). Status: open
- **github-advanced-security** `.github/workflows/pulumi-bootstrap.yml:64`: ## zizmor (MegaLinter ACTION_ZIZMOR) / dangerous use of GitHub App tokens: app token inherits blanket installation permissions [Show more details](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/security/code-scanning/5532). Status: open
- **github-advanced-security** `.github/workflows/build.yml:276`: ## zizmor (MegaLinter ACTION_ZIZMOR) / runtime artifacts potentially vulnerable to a cache poisoning attack: enables caching by default [Show more details](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/security/code-scanning/5523). Status: open
- **github-advanced-security** `.github/workflows/build.yml:362`: ## zizmor (MegaLinter ACTION_ZIZMOR) / runtime artifacts potentially vulnerable to a cache poisoning attack: enables caching by default [Show more details](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/security/code-scanning/5524). Status: open
- **github-advanced-security** `.github/workflows/build.yml:503`: ## zizmor (MegaLinter ACTION_ZIZMOR) / runtime artifacts potentially vulnerable to a cache poisoning attack: enables caching by default [Show more details](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/security/code-scanning/5525). Status: open
- **github-advanced-security** `.github/workflows/bump.yaml:39`: ## zizmor (MegaLinter ACTION_ZIZMOR) / dangerous use of GitHub App tokens: app token inherits blanket installation permissions [Show more details](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/security/code-scanning/5527). Status: open
- **github-advanced-security** `.github/workflows/pulumi-bootstrap.yml:102`: ## zizmor (MegaLinter ACTION_ZIZMOR) / credential persistence through GitHub Actions artifacts: does not set persist-credentials: false [Show more details](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/security/code-scanning/5531). Status: open
- **github-advanced-security** `.github/workflows/pulumi-bootstrap.yml:49`: ## zizmor (MegaLinter ACTION_ZIZMOR) / credential persistence through GitHub Actions artifacts: does not set persist-credentials: false [Show more details](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/security/code-scanning/5530). Status: open
- **github-advanced-security** `.github/workflows/docs.yml:86`: ## zizmor (MegaLinter ACTION_ZIZMOR) / credential persistence through GitHub Actions artifacts: does not set persist-credentials: false [Show more details](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/security/code-scanning/5529). Status: open
- **github-advanced-security** `.github/workflows/docs.yml:50`: ## zizmor (MegaLinter ACTION_ZIZMOR) / credential persistence through GitHub Actions artifacts: does not set persist-credentials: false [Show more details](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/security/code-scanning/5528). Status: open
- **github-advanced-security** `.github/workflows/build.yml:None`: ## zizmor (MegaLinter ACTION_ZIZMOR) / credential persistence through GitHub Actions artifacts: does not set persist-credentials: false [Show more details](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/security/code-scanning/5521). Status: open
- **github-advanced-security** `.github/workflows/build.yml:546`: ## zizmor (MegaLinter ACTION_ZIZMOR) / credential persistence through GitHub Actions artifacts: does not set persist-credentials: false [Show more details](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/security/code-scanning/5520). Status: open
- **github-advanced-security** `.github/workflows/build.yml:511`: ## zizmor (MegaLinter ACTION_ZIZMOR) / credential persistence through GitHub Actions artifacts: does not set persist-credentials: false [Show more details](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/security/code-scanning/5519). Status: open

## #803 ci(security): security remediations (open)

- No review comments.
