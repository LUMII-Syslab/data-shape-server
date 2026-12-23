# SPARQL Endpoint Schema Knowledge Graph

A resource of the schemas of existing SPARQL endpoints, both in the form of a knowledge graph and in the form of DSS database dumps, is available as a repository [Data Schemas for Public SPARQL Endpoints](https://doi.org/10.5281/zenodo.25378487) on Zenodo and can be queried online at https://qlever.semtech.lv/schemas .

Interactive query examples are available in [Data Schema Knowledge Graph Queries](./queries/SchemaAnalysis.html). 
[SPARQL Workbook](./queries/SPARQL-Workbook.html) in the context of the [queries folder](./queries) provides design time access to the workbook creation. 

Choosing the DSS schema `s27_https_qlever_semtech_lv_api_schemas` in [ViziQuer Playground](https://viziquer.app) allows creating visual schema diagram of the schema KG, as well as visual queries over the KG data. Choosing a schema of a particular endpoint shall allow creating visual diagrams of its schema (or schema fragment; the size of the diagram is to be considered).


## Extraction Pipeline

<img width="720" height="242" alt="Schema_Flow" src="https://github.com/user-attachments/assets/b6d05464-d1b8-4ae3-b73f-dac51514e956" />

## Select the endpoints
The SPARQL endpoints for the schemas to be included in the library have been collected from various resources on internet, including Linked Open Data Cloud, IndeGx, Agentic Data Catalogue, Wikidata list of SPARQL Endpoints, CHeCloud, Linked Data Finland , Expasy SPARQL  and custom European-related endpoint collections, or are obtained by noticing a link to a data set in a research literature, presentation, private communication or a custom web search. 

## Extract the schemas
Use [OBIS Schema Extractor](https://github.com/LUMII-Syslab/OBIS-SchemaExtractor) over each of the endpoint in the set of the selected endpoint set. 

There have been 274 endpoints with successful extraction in the date range from November 25 to December 16, 2026, using Extractor version 3.0.0; their schemas are labelled by Schemas27 tag in the collection. 24 extra schemas have been considered from earlier extraction (Extractor version 2.8.1, in April - August 2026), collected in a similar way.

For the Schemas27 collection the sample configuration file for the extraction has been `sample-config.yml`, where the endpointUrl parameter has been replaced by the actual endpoint URL. Essentially:
- no endpoint in the collection has the named graph specified for the extraction,
- the classification property `rdf:type` has been used as the sole property for the schema extraction from all endpoints,
- in the case of a property-to-property relation extraction failure (retrieving all other queries in the context of a source query), the LIMIT-bound and/or instance-level queries have been used to estimate the set of other queries related to the source query; after that the pairs of the source query with any non-confirmed other query were checked individually; the statistics of a matching property pair is left to be estimated (`limitsPlusSimple` mode),
- the cardinalities have been calculated on the property level only (not for the properties in the source/target class context),
- the datatype statistics for property objects and property objects in a property subject class context has been computed from a sampled population
- there have been extra timeouts introduced for large and small queries, as defined in the extractor.

The schemas exported earlier have been processed in accordance with the same principles (the instance-level fallback queries that may improve the extraction quality have not been available there).

The parameters for the extraction of each schema have been stored in the schema itself, as well as reflected in the schema information within the created schema KG.

## Import the schemas
The schemas have been imported into DSS database, using the [DSS import utility](https://github.com/LUMII-Syslab/data-shape-server/tree/main/import-generic). The schemas from Schemas27 and the earlier Schemas26n collection have been imported with the newest importer version.

After the schema batch import the set of the new automatically generated prefixes was manually reviewed and changes have been applied (the importer has written the new prefix form proposals in `public.ns_list` table with `confirmed=false` and the involved schema list in `schemas`; the review goes by writing the value to use in `prefix_plus` and then propagating the change to the involved schemas).

The observed needs (on the basis of earlier import versions) for tuning entity display name presentations have been incorporated into the import utility code, so no display name tuning was performed after the automated import step.

The imported schemas can be served by a [Data Shape Server](https://github.com/LUMII-Syslab/data-shape-server) to the [ViziQuer](https://github.com/LUMII-Syslab/viziquer) application and other clients.

The runtime versions of the [Data Shape Server](https://dss.semtech.lv/) access and [ViziQuer Playground](https://viziquer.app) are available, as well.

## Create the schema KG
The structure of the schema KG is described in the [ontology description](https://github.com/LUMII-Syslab/data-shape-server/tree/main/schema-export/ontology) and the KG creation process in the parent folder - the [Schema export unitily of the Data Shape Server](https://github.com/LUMII-Syslab/data-shape-server/tree/main/schema-export).

`schemas_27.csv` is the list of the names of the DSS database schemas that have been exported into the KG format. Each of these schemas is carrying its `Schemas27` or `Schemas26n` tag from the DSS database.

There have been additional tags assigned (cf. `service_collections_27.n3` file) to the schemas based on their observed presence in the considered endpoint catalogues. The mappings have been custom-crafted, based on exact form correspondence as well as correspondence to the text variants and possibly also alternative presentations. 

## Schema Quality Analysis
The queries [Quality markers for class outgoing and incoming property connections](./queries/SchemaAnalysis.html#Q_01_ClassMarkers) and [Quality markers for property-to-class and property-to-property connections](./queries/SchemaAnalysis.html#Q_02_PropMarkers) describe the quality scores that the connections for the classes and properties has received during the schema extraction. The quality at least 4 can allow making reasonable assumptions about the connections of the particular class or property in applications and in data analysis.

 

### Acknowledgements

This work has been supported in part by Latvian Science Council project lzp-2024/1-0665 "What is in your Knowledge Graph", implementes at [Institute of Mathematics and Computer Science, University of Latvia](https://lumii.lv).
