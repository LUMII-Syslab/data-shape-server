# About

This folder provides the ontology for the DSS schema presentation in a Knowledge Graph RDF triple format, both in OWL ontology format, using designated annotations for class-to-property connections (along with the property domain and range assertions), and as a SHACL shapes specification.

# Ontology explanation
The core fragment of the ontology, in a visual form:

<img width="1336" height="1317" alt="image" src="https://github.com/user-attachments/assets/acf11389-73df-480c-b642-c46aa28cfe28" />

The data schema ontology is based on the central (meta-)classes Classifier and Property, where a property is an entity reference (EntityReference, with URI, namespace and local name), while a classifier can be a ClassifierResource that is an entity reference, or ClassifierLiteral that has the classification text (classifText) and datatype instead. Importantly, each classifier has a classification property (classificationProperty), being rdf:type or other property, that relates its represented resources to the classifier itself.

The frequencies for classes (classifiers) and properties are recorded in their instanceCount and tripleCount attributes, respectively, while objectTripleCount and dataTripleCount for a property counts the triples with this property that have in its object position an IRI/blank node, or a literal.

The ClassToProperty class reflects information of class being a source for a property (i.e., a class instance can be a subject in a triple with the property), with tri-pleCount for frequency and objectTripleCount and dataTripleCount for property triples with the subject in the respective class and object being an IRI/blank node, or a literal. PropertyToClass lists the facts of class instances being objects of property triples, with tripleCount holding the frequency.

The schema can store the maximum cardinality and inverse maximum cardinality on the property level (in the Property class), as well as both maximum and minimum cardinality information for a property in context (in the ClassPropertyRel class). Value 1 shall typically be used as informative cardinality information, where applicable.

A further important block in the schema is ClassPropertyClassRel that contains links to “other end” classes for class and property pairs encoded in ClassPropertyRel. The class-property-class relation information provides a finer-grained view on the class and property structure since not all pairs of property source and target classes may make valid class-property-class patterns in a data set . From the practical view-point, the detailed relation helps providing meaningful frequency information in data schema visualization on property-labelled edges connecting nodes correspond-ing to the classes.

PropertyPropertyRel, with subclasses Following, CommonSubject and CommonObject cover the patterns of property co-occurrence in the data set:
- q follows p, if ?x p ?y and ?y q ?z for some ?x, ?y, ?z
- p and q have common object, if ?x p ?y and ?z q ?y for some ?x, ?y, ?z, and
- p and q have common subject, if ?x p ?y and ?x q ?z for some ?x, ?y, ?z.

Property-property relations can be practically used in context-aware SPARQL query auto-completion when the relevant properties for a variable are to be suggested and the variable already participates in some triples, yet the class information for the variable is not available (the variable may even match a resource that does not have class information at all). The property-property relations may be relevant also for drawing extended class structure diagrams since the connections among the resources in a data set can go via intermediate resources that may not have class information assigned.

The current semantics of tripleCount in PropertyPropertyRel is counting the triples of property2 in the context of all entities that are attached to the respective (subject or object) position of property1 (so, the common object and common subject relations can have different tripleCount, if viewed in the other direc-tion). This is sufficient for the practical application of ordering the auto-completion suggestions, starting from the more important ones, however, other relation size as-pects such as pattern count or (distinct) joint instance count could be considered relevant, as well.

domainClass and rangeClass identify a property domain or range in the strict ontological sense. principalEndClass for ClassPropertyRel (made of a property p and a class c) is a local domain (for Proper-tyToClass items) or range (for ClassToProperty items) assertion for the property p in respective target or source class c context.


## Acknowledgements

Supported in part by Latvian Science Council project lzp-2024/1-0665 "What is in your Knowledge Graph" (since 2025).
