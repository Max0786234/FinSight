# SEC Data Dictionary

## File roles

### SUB
The `SUB` file contains one row per filing submission in the SEC XBRL dataset. It includes metadata such as company identifiers, filing form, period, and filing timestamps.

Key fields:

- `adsh` : accession number; primary filing identifier
- `cik` : company identifier
- `name` : company name
- `form` : filing form (for example 10-Q or 10-K)
- `period` : reporting period end date
- `fy` : fiscal year
- `fp` : fiscal period
- `filed` : filing date
- `accepted` : SEC acceptance timestamp
- `instance` : XBRL instance file name

### TAG
The `TAG` file provides tag metadata, description labels, and taxonomy version. This is how the SEC organizes concept definitions.

Key fields:

- `tag` : XBRL concept name
- `version` : taxonomy version
- `datatype` : type of the numeric or text data
- `tlabel` : label for the tag
- `doc` : documentation text

### NUM
The `NUM` file contains numeric values for tags. It is the key analytical data source for financial metrics.

Key fields:

- `adsh` : filing accession identifier
- `tag` : financial concept tag
- `version` : taxonomy version
- `ddate` : statement date
- `qtrs` : quarter count (or relevant encoding)
- `uom` : unit of measure
- `value` : numeric value

### PRE
The `PRE` file describes the presentation hierarchy: which tags appear in which statements and in what order.

Key fields:

- `adsh` : filing accession identifier
- `report` : report sequence or section id
- `line` : order within the presentation
- `stmt` : statement type (`BS`, `IS`, `CF`, etc.)
- `tag` : concept tag
- `plabel` : presentation label

## Relationship summary

The raw SEC data can be understood as a set of connected tables:

1. `SUB` gives company filing metadata.
2. `TAG` defines the accounting concept names.
3. `NUM` stores the actual fact values for those concepts within each filing.
4. `PRE` explains how those concepts are grouped in statements and reported to users.

## Standardization approach

The project will normalize raw XBRL tags into a standard concept layer, for example:

- Revenue
- Operating Income
- Net Income
- Cash
- Assets
- Liabilities
- Operating Cash Flow
- CapEx

This requires a documented mapping and a policy to skip ambiguous tags rather than inventing unsupported metrics.
