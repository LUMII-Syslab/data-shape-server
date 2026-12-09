const { createHash } = require('node:crypto')
const { isIP } = require('node:net')

const genericSegments = new Set([
  'class', 'classes', 'concept', 'concepts', 'def', 'id', 'namespace', 'namespaces',
  'ns', 'ontology', 'ontologies', 'properties', 'property', 'rdf', 'resource',
  'resources', 'schema', 'schemas', 'term', 'terms', 'vocab', 'vocabulary',
])
const countryDomainCategories = new Set(['ac', 'co', 'com', 'edu', 'go', 'gov', 'ne', 'net', 'or', 'org'])
const maxPrefixLength = 32

function normalizeToken(text) {
  return text.toLowerCase().normalize('NFKD').replace(/\p{M}/gu, '')
    .replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '')
}

function getPathToken(segment) {
  try {
    segment = decodeURIComponent(segment)
  } catch {
    // A malformed escape can still contain a recognizable name.
  }
  return normalizeToken(segment.replace(/\.(owl|rdf|ttl|nt|n3|trig|jsonld|xml|html)$/i, ''))
}

function isMeaningfulPathToken(token) {
  return token && !genericSegments.has(token)
    && !/^(?:v(?:ersion)?_?)?\d+(?:_\d+)*$/.test(token)
    && !/^[0-9a-f]{12,}$|^[0-9a-f]{8}_(?:[0-9a-f]{4}_){3}[0-9a-f]{12}$/.test(token)
}

function getHostToken(hostname) {
  if (isIP(hostname.replace(/^\[|\]$/g, ''))) return ''

  const labels = hostname.replace(/\.$/, '').split('.')
  const tld = labels.pop()
  if (tld.length === 2 && labels.length > 1 && countryDomainCategories.has(labels[labels.length - 1])) {
    labels.pop()
  }
  return normalizeToken(labels.pop() ?? tld)
}

function limitPrefix(token, length = maxPrefixLength) {
  const startsWithLetter = /^[a-z]/.test(token)
  return (startsWithLetter ? token : `ns_${token}`).slice(0, length).replace(/_+$/, '')
}

function getPrefixCandidates(namespace) {
  const hash = createHash('sha256').update(namespace).digest('hex').slice(0, 8)
  let url
  try {
    url = new URL(namespace)
  } catch {
    return [`ns_${hash}`]
  }
  if (!url.hostname) return [`ns_${hash}`]

  const owlVersion = /^https?:\/\/www\.w3\.org\/2002\/(\d+)\/owl#$/.exec(namespace)
  if (owlVersion) return [`owl_${owlVersion[1]}`, `owl_${owlVersion[1]}_${hash}`]

  const host = getHostToken(url.hostname)
  const pathTokens = url.pathname.split('/').filter(Boolean).map(getPathToken)
  const meaningfulPathTokens = pathTokens.filter(isMeaningfulPathToken)
  const pathName = meaningfulPathTokens.pop()
  const base = pathName ?? (host || 'ns')
  const candidates = []
  if (pathName || host) candidates.push(limitPrefix(base))

  if (pathName) {
    const parent = meaningfulPathTokens.reverse().find(token => token !== pathName)
    if (parent) candidates.push(limitPrefix(`${parent}_${pathName}`))
    if (host && host !== pathName) candidates.push(limitPrefix(`${host}_${pathName}`))
  } else if (host) {
    const suffix = pathTokens[pathTokens.length - 1]
    if (genericSegments.has(suffix) && suffix !== host) candidates.push(limitPrefix(`${host}_${suffix}`))
  }

  candidates.push(`${limitPrefix(base, maxPrefixLength - hash.length - 1)}_${hash}`)
  return [...new Set(candidates)]
}

module.exports = { getPrefixCandidates }
