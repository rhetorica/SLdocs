# RLVa Documentation
This is a project to fully document the behavior and design of the alternative implementation of RestrainedLove (see rlv/README.md) maintained by Kitty Barnett. RLVa was designed by looking at the RestrainedLove API specification and has little or no code in common with the original. As a result there have been many subtle differences in behavior that have been worked out over a long period of time. Additionally, RLVa includes unique new features, such as @setsphere, @setoverlay, and @setgroup, which have no perfect equivalent in RLV.

RLVa has never had its own exhaustive documentation, rendering it difficult to use and to understand. This is a particularly unfortunate situation as it is much more common and popular than the original RLV: downstream from Kitty's original Catznip viewer, RLVa has been widely implemented within the most-popular alternative viewers, Firestorm and Singularity, and has even been considered for inclusion in the official Second Life viewer.

A skeleton of RLVa documentation was started by Kitty [on GitHub](https://github.com/KittyBarnett/rlva-docs/tree/main) two years ago but has been abandoned, as she has largely withdrawn from Second Life due to the pressures of project leadership. The official Catznip website is also defunct. As a result it has been difficult or impossible to even determine what commands RLVa actually implements without looking at the source code.

The [Firestorm viewer's code](https://github.com/FirestormViewer/phoenix-firestorm) is recommended as the target reference implementation to document, as Kitty was known to be contributing bugfixes to it up until her sabbatical.

The final deliverable for the RLVa section of this project should be a counterpart to the RLV section, with cross-references between the two, but should maintain its tight relevance to RLVa specifically. Ideally they should be documented separately before any comparison.

An extremely barebones table listing all the RLVa commands is included at rlva/RLVa Protocol.txt; having made it myself, I can vouch for its accuracy but not its usefulness.