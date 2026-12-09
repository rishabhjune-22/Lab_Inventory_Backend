# IIT Bhilai academic catalogue import

Verified on 9 December 2026 against official IIT Bhilai academic, department, programme and admission listings. The reviewed snapshot is stored in `accounts/data/iitbhilai_academics.json`.

This imports degree-programme options and their published branches/disciplines. It does not import individual semester subjects, entrance-examination eligibility subjects, or every PhD research topic.

Sources: [Academic departments](https://www.iitbhilai.ac.in/index.php?pid=nav_department), [Institute programme summary](https://www.iitbhilai.ac.in/index.php?pid=admin_aboutiitbh), [Programme schedule](https://www.iitbhilai.ac.in/index.php?pid=new_schedule_programs), [MSc admissions](https://www.iitbhilai.ac.in/index.php?pid=adm_msc), [PhD admissions](https://www.iitbhilai.ac.in/index.php?pid=adm_phd_new), [Executive MTech admissions](https://www.iitbhilai.ac.in/index.php?pid=adm_emtech), [PG manual / conversion paths](https://www.iitbhilai.ac.in/index.php?pid=pg_manual).

Direct page opens were unavailable in the research tools; the source data was obtained from indexed extracts of these official pages and cross-checked between listings. This is a dated, reviewed snapshot, not an automatically refreshed feed.

## Imported academic options

| Programme | Published branches / specializations |
| --- | --- |
| B.Tech | Computer Science and Engineering; Data Science and Artificial Intelligence; Electrical Engineering; Electronics and Communication Engineering; Materials Science and Metallurgical Engineering; Mechanical Engineering; Mechatronics Engineering |
| M.Tech | Bioengineering; Biomedical Devices; Computer Science and Engineering; Data Science and Artificial Intelligence; Electronics and Communication Engineering; Microelectronics and VLSI; Control and Instrumentation; Power Systems and Power Electronics; Electric Vehicle Technology; Materials Science and Metallurgical Engineering; Design and Manufacturing; Thermal and Fluids Engineering; Mechatronics Engineering |
| M.Sc | Chemistry; Mathematics and Computing; Physics |
| Ph.D | Bioscience and Biomedical Engineering; Chemistry; Computer Science and Engineering; Data Science and Artificial Intelligence; Electrical Engineering; Electronics and Communication Engineering; Liberal Arts; Materials Science and Metallurgical Engineering; Mathematics; Mechanical Engineering; Mechatronics Engineering; Physics |
| Executive M.Tech | Advanced Electrical Vehicle System; Artificial Intelligence; Applied Mechatronics and Robotics; Data Science and Data Analytics |
| M.Sc-Ph.D (Dual Degree) | Published conversion path; choose the applicable academic branch. No specialization mapping inferred. |
| M.Tech-Ph.D (Dual Degree) | Published conversion path; choose the applicable academic branch. No specialization mapping inferred. |

The catalogue contains 11 academic departments, 25 distinct academic branches, 7 degree/programme options (including two dual-degree conversion paths), and 39 course-specific branch/specialization options.

## Departments and branches

Existing departments are matched by recognized name/code aliases. The application keeps its existing CSE and ME IDs/codes, so staff assignments, packet ownership, spare balances, labels, and audit history remain intact. The JSON contains the verified department list and offering-department links for each branch.

Student academic branches are stored separately from inventory-owning departments. For example, Data Science and Artificial Intelligence is a discipline offered through CSE rather than an invented DSAI department. Executive branches have no department assigned where the admission listing does not publish an explicit owner. New departments created through the superadmin UI also receive a matching base branch for signup; additional branches are managed under Academic branches / disciplines.

## Import and repeat runs

```sh
python3 manage.py migrate
python3 manage.py import_iitbhilai_academics --dry-run
python3 manage.py import_iitbhilai_academics
```

The command uses an existing active superadmin as the actor (`--user USERNAME` can select one). It imports only the reviewed local snapshot. It adds missing entries and fills missing official links; it does not delete custom entries, rename existing aliases such as `mtech`, reactivate disabled options, change student profile text, or move stock. Ambiguous aliases/conflicting ownership abort the whole import. Repeat runs do not add duplicates. The dry run rolls back all changes.

Existing profile branch and course strings remain as snapshots. Nullable catalogue links are backfilled where the existing value is recognized. Requesters can still request in-stock items across all departments; their academic branch does not grant staff permissions.

## Source distinctions

- DSAI is an academic discipline/branch, not a separate department in the department directory; its regular programmes are offered by CSE.
- Executive MTech is kept separate from regular MTech. Its four branches cover advertised 2025-2027 cohorts; availability varies by intake. Senate-approved proposals without advertised offerings are excluded.
- MSc-PhD and MTech-PhD are published conversion paths. No additional course-specific branch mappings are inferred for these conversion options.
- BTech Honours is represented under B.Tech rather than duplicated as another base degree. Centres are not imported as departments.
- The current PhD admission listing has 12 disciplines. Older manuals additionally mention Electric Vehicle Technology; that outdated PhD mapping is not imported.
- Department short codes are local identifiers. Existing codes and IDs are retained when recognized; new defaults follow published institute abbreviations.
- Executive branch offering departments are left unassigned where the cited admission listing does not explicitly identify them.

## Synchronized signup

Signup is ordered Course → Branch → Specialization. Course-to-branch links are explicit, and each specialization belongs to a course/branch pair. Migration 0005 derives initial links from the existing reviewed specialization mappings. Dual-degree conversion options inherit the corresponding MSc/MTech branch choices; their specialization lists remain empty unless explicitly configured by the superadmin. Course or branch changes clear dependent selections in the browser, and signup validates the same relationships inside the registration transaction. Existing user profile values and inventory are unaffected.
