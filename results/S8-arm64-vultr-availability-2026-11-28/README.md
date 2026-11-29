# S-8 ARM64 on Vultr: no suitable hardware available (2026-11-28)

These are raw responses from the Vultr API v2, saved unmodified. They were queried with the owner's account on 2026-11-28 at about 17:58 UTC.

| File | Request |
|---|---|
| `plans-metal.json` | `GET /v2/plans-metal?per_page=500`: every bare-metal plan (23) |
| `plans-all.json` | `GET /v2/plans?per_page=500&type=all`: every cloud plan (139) |
| `regions.json` | `GET /v2/regions?per_page=500`: every region (33) |
| `avail-vbm.txt` | `GET /v2/regions/<id>/availability?type=vbm` for all 33 regions |
| `avail-all.txt` | `GET /v2/regions/<id>/availability?type=all` for all 33 regions |

## Findings
- **ARM64 bare metal:** 22 of the 23 bare-metal plans are Intel or AMD x86-64. The only ARM64 plan is `vbm-72c-480gb-gh200-gpu`: NVIDIA Grace, Neoverse V2, an Armv9 core that would support FEAT_DIT, at $1.99/h. Its listing shows:
  - `"deploy_ondemand": false`;
  - `"locations": []`;
  - no availability in any of the 33 regions (`avail-vbm.txt` and `avail-all.txt` contain no `gh200`).

  It cannot be deployed.
- **ARM64 cloud plans:** none of the 139 cloud plans (vc2, vhf, vhp, voc, vcg, vdm, vx1) is ARM64. In any case, every cloud plan is a virtual machine, which S-8 rejects (`kern.hv_vmm_present: 0` or `systemd-detect-virt: none` is required).

**Conclusion:** Vultr offers no ARM64 hardware that can be deployed and meets the S-8 conditions. The ARM64 measurement cannot be made on Vultr. Nothing was rented for it.

Copyright 2026 Ahmed Ibrahim; Apache-2.0.
