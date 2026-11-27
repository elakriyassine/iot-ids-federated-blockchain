// SPDX-License-Identifier: MIT
pragma solidity ^0.8.19;

contract FLTrustRegistry {

    enum VoteDecision { NONE, ACCEPT, REJECT, ABSTAIN }

    enum RoundPhase {
        NOT_STARTED,
        HASH_SUBMISSION,
        VOTING,
        VOTING_FINALIZED,
        GLOBAL_MODEL_REGISTERED,
        FINALIZED
    }

    struct AgentInfo {
        string name;
        bool isRegistered;
        bool isExcluded;
    }

    // --- State ---
    address public deployer;
    address public aggregator;
    address[] public agentAddresses;
    mapping(address => AgentInfo) public agents;
    mapping(address => uint256) public trustScores;

    // Snapshot of active participants per round
    mapping(uint256 => mapping(address => bool)) public activeInRound;
    mapping(uint256 => uint256) public roundActiveCount;
    mapping(uint256 => uint256) public roundExpectedVoteCount;

    // roundId => voter => candidate => decision
    mapping(uint256 => mapping(address => mapping(address => VoteDecision))) public votes;
    mapping(uint256 => mapping(address => mapping(address => bool))) public hasVoted;

    // roundId => agent => modelHash
    mapping(uint256 => mapping(address => bytes32)) public modelHashes;
    mapping(uint256 => mapping(address => bool)) public hasSubmittedHash;

    // roundId => candidate => consensus decision
    mapping(uint256 => mapping(address => VoteDecision)) public roundDecision;

    // Round progression state
    mapping(uint256 => RoundPhase) public roundPhase;
    mapping(uint256 => bytes32) public roundGlobalModelHash;
    mapping(uint256 => bytes32) public roundMerkleRoot;
    mapping(uint256 => uint256) public roundTimestamp;
    mapping(uint256 => uint256) public roundVoteCount;

    uint256 public currentRound;
    uint256 public constant TRUST_SCALE = 1000;
    uint256 public constant REWARD = 50;
    uint256 public constant PENALTY = 150;
    uint256 public constant THRESHOLD = 200;
    uint256 public constant AGENT_COUNT = 5;
    // Majorite relative (v2) : floor(votants / 2) + 1 avec votants = actifs - 1 ; decision seulement si votants >= 2
    uint256 public constant MIN_ACTIVE_FOR_DECISION = 3;

    // --- Events ---
    event AgentRegistered(address indexed agent, string name);
    event AggregatorSet(address indexed aggregator);
    event RoundOpened(uint256 indexed roundId, uint256 activeAgents, uint256 expectedVotes);
    event ModelHashSubmitted(uint256 indexed roundId, address indexed agent, bytes32 hash);
    event VotingPhaseStarted(uint256 indexed roundId);
    event VoteSubmitted(uint256 indexed roundId, address indexed voter,
                        address indexed candidate, VoteDecision decision);
    event VotingFinalized(uint256 indexed roundId, uint256 voteCount, bool isPartial);
    event GlobalModelRegistered(uint256 indexed roundId, bytes32 globalModelHash, bytes32 merkleRoot);
    event RoundFinalized(uint256 indexed roundId);
    event TrustUpdated(address indexed agent, uint256 oldTrust, uint256 newTrust);
    event AgentExcluded(uint256 indexed roundId, address indexed agent, uint256 finalTrust);
    event ConsensusResult(uint256 indexed roundId, address indexed agent, VoteDecision result);

    // --- Modifiers ---
    modifier onlyAggregator() {
        require(msg.sender == aggregator, "Only aggregator");
        _;
    }

    // --- Constructor ---
    constructor(address[] memory _agents, string[] memory _names, address _aggregator) {
        require(_agents.length == _names.length, "Length mismatch");
        require(_agents.length == AGENT_COUNT, "Need exactly 5 agents");
        require(_aggregator != address(0), "Zero aggregator address");
        deployer = msg.sender;
        aggregator = _aggregator;
        emit AggregatorSet(_aggregator);
        for (uint256 i = 0; i < _agents.length; i++) {
            require(_agents[i] != address(0), "Zero address");
            require(!agents[_agents[i]].isRegistered, "Duplicate agent");
            agents[_agents[i]] = AgentInfo(_names[i], true, false);
            trustScores[_agents[i]] = TRUST_SCALE;
            agentAddresses.push(_agents[i]);
            emit AgentRegistered(_agents[i], _names[i]);
        }
    }

    // --- Dynamic / State Views ---
    function getActiveAgentCount() public view returns (uint256) {
        uint256 count = 0;
        for (uint256 i = 0; i < agentAddresses.length; i++) {
            if (!agents[agentAddresses[i]].isExcluded) {
                count++;
            }
        }
        return count;
    }

    function getExpectedVoteCount() public view returns (uint256) {
        uint256 active = getActiveAgentCount();
        if (active <= 1) return 0;
        return active * (active - 1);
    }

    // Round Snapshot Views
    function getRoundActiveAgentCount(uint256 roundId) external view returns (uint256) {
        return roundActiveCount[roundId];
    }

    function getRoundExpectedVoteCount(uint256 roundId) external view returns (uint256) {
        return roundExpectedVoteCount[roundId];
    }

    function wasActiveInRound(uint256 roundId, address agent) external view returns (bool) {
        return activeInRound[roundId][agent];
    }

    // --- Round Management Workflow ---

    // 1. Open Round (Aggregator) -> Snapshots active participant set -> HASH_SUBMISSION
    function openRound(uint256 roundId) external onlyAggregator {
        require(roundId == currentRound + 1, "Rounds must be monotonic");
        require(
            roundId == 1 || roundPhase[roundId - 1] == RoundPhase.FINALIZED,
            "Previous round not finalized"
        );
        require(roundPhase[roundId] == RoundPhase.NOT_STARTED, "Already opened");

        currentRound = roundId;
        roundPhase[roundId] = RoundPhase.HASH_SUBMISSION;
        roundTimestamp[roundId] = block.timestamp;

        // Snapshot currently active agents for this round
        uint256 active = 0;
        for (uint256 i = 0; i < agentAddresses.length; i++) {
            address agent = agentAddresses[i];
            if (!agents[agent].isExcluded) {
                activeInRound[roundId][agent] = true;
                active++;
            }
        }
        roundActiveCount[roundId] = active;
        roundExpectedVoteCount[roundId] = active > 1 ? active * (active - 1) : 0;

        emit RoundOpened(roundId, active, roundExpectedVoteCount[roundId]);
    }

    // 2. Submit Model Hash (Active Agents in Round)
    function submitModelHash(uint256 roundId, bytes32 hash) external {
        require(agents[msg.sender].isRegistered, "Not registered");
        require(activeInRound[roundId][msg.sender], "Agent not active in this round");
        require(roundPhase[roundId] == RoundPhase.HASH_SUBMISSION, "Not hash submission phase");
        require(!hasSubmittedHash[roundId][msg.sender], "Hash already submitted");
        require(hash != bytes32(0), "Empty hash");

        modelHashes[roundId][msg.sender] = hash;
        hasSubmittedHash[roundId][msg.sender] = true;
        emit ModelHashSubmitted(roundId, msg.sender, hash);
    }

    // 3. Start Voting Phase (Aggregator) -> VOTING
    function startVotingPhase(uint256 roundId) external onlyAggregator {
        require(roundPhase[roundId] == RoundPhase.HASH_SUBMISSION, "Not hash submission phase");
        for (uint256 i = 0; i < agentAddresses.length; i++) {
            address agent = agentAddresses[i];
            if (activeInRound[roundId][agent]) {
                require(hasSubmittedHash[roundId][agent], "Not all active agents submitted hashes");
            }
        }

        roundPhase[roundId] = RoundPhase.VOTING;
        emit VotingPhaseStarted(roundId);
    }

    // 4. Submit Vote (Active Agents in Round)
    function submitVote(uint256 roundId, address candidate, VoteDecision decision) external {
        require(roundPhase[roundId] == RoundPhase.VOTING, "Not voting phase");
        require(agents[msg.sender].isRegistered, "Voter not registered");
        require(activeInRound[roundId][msg.sender], "Voter not active in this round");
        require(agents[candidate].isRegistered, "Candidate not registered");
        require(activeInRound[roundId][candidate], "Candidate not active in this round");
        require(msg.sender != candidate, "Cannot self-vote");
        require(!hasVoted[roundId][msg.sender][candidate], "Already voted");
        require(hasSubmittedHash[roundId][msg.sender], "Voter has no model hash");
        require(hasSubmittedHash[roundId][candidate], "Candidate has no model hash");
        require(
            decision == VoteDecision.ACCEPT ||
            decision == VoteDecision.REJECT ||
            decision == VoteDecision.ABSTAIN,
            "Invalid vote"
        );

        votes[roundId][msg.sender][candidate] = decision;
        hasVoted[roundId][msg.sender][candidate] = true;
        roundVoteCount[roundId]++;
        emit VoteSubmitted(roundId, msg.sender, candidate, decision);
    }

    // Helper: count votes for a specific candidate
    function _countCandidateVotes(uint256 roundId, address candidate) internal view returns (
        uint256 acceptCount,
        uint256 rejectCount,
        uint256 candidateReceived
    ) {
        for (uint256 j = 0; j < agentAddresses.length; j++) {
            address voter = agentAddresses[j];
            if (voter == candidate || !activeInRound[roundId][voter]) continue;
            if (hasVoted[roundId][voter][candidate]) {
                candidateReceived++;
                VoteDecision v = votes[roundId][voter][candidate];
                if (v == VoteDecision.ACCEPT) acceptCount++;
                else if (v == VoteDecision.REJECT) rejectCount++;
            }
        }
    }

    // Helper: check candidate quorums and decidability across all active candidates
    function _checkCandidateQuorums(
        uint256 roundId,
        uint256 votersPerCandidate,
        uint256 majority
    ) internal view returns (bool quorumsReached, bool allDecidable) {
        for (uint256 i = 0; i < agentAddresses.length; i++) {
            address candidate = agentAddresses[i];
            if (!activeInRound[roundId][candidate]) continue;

            (uint256 acceptCount, uint256 rejectCount, uint256 candidateReceived) = _countCandidateVotes(roundId, candidate);

            if (candidateReceived < majority) {
                return (false, false);
            }

            bool isDecidable = (acceptCount >= majority) ||
                               (rejectCount >= majority) ||
                               (candidateReceived == votersPerCandidate);
            if (!isDecidable) {
                return (true, false);
            }
        }
        return (true, true);
    }

    // Helper: apply consensus decision and trust update for a candidate
    function _applyConsensusDecision(
        uint256 roundId,
        address candidate,
        uint256 acceptCount,
        uint256 rejectCount,
        uint256 majority
    ) internal {
        VoteDecision result;
        uint256 oldTrust = trustScores[candidate];
        uint256 newTrust = oldTrust;

        if (acceptCount >= majority) {
            result = VoteDecision.ACCEPT;
            newTrust = oldTrust + REWARD;
            if (newTrust > TRUST_SCALE) newTrust = TRUST_SCALE;
        } else if (rejectCount >= majority) {
            result = VoteDecision.REJECT;
            newTrust = oldTrust > PENALTY ? oldTrust - PENALTY : 0;
            if (newTrust < THRESHOLD) {
                agents[candidate].isExcluded = true;
                emit AgentExcluded(roundId, candidate, newTrust);
            }
        } else {
            result = VoteDecision.ABSTAIN;
        }

        roundDecision[roundId][candidate] = result;

        if (newTrust != oldTrust) {
            trustScores[candidate] = newTrust;
            emit TrustUpdated(candidate, oldTrust, newTrust);
        }
        emit ConsensusResult(roundId, candidate, result);
    }

    // Diagnostic View Function: checks if voting phase can be finalized
    function canFinalizeVoting(uint256 roundId) external view returns (
        bool canFinalize,
        uint256 receivedVotes,
        uint256 expectedVotes,
        bool fullVoteSet,
        bool globalQuorumReached,
        bool candidateQuorumsReached
    ) {
        receivedVotes = roundVoteCount[roundId];
        expectedVotes = roundExpectedVoteCount[roundId];

        // v2 : moins de 2 votants eligibles par candidat -> aucune decision, finalisation toujours possible
        if (roundPhase[roundId] == RoundPhase.VOTING && roundActiveCount[roundId] < MIN_ACTIVE_FOR_DECISION) {
            return (true, receivedVotes, expectedVotes, receivedVotes == expectedVotes, false, false);
        }
        if (roundPhase[roundId] != RoundPhase.VOTING || expectedVotes == 0) {
            return (false, receivedVotes, expectedVotes, false, false, false);
        }

        fullVoteSet = (receivedVotes == expectedVotes);
        if (fullVoteSet) {
            return (true, receivedVotes, expectedVotes, true, true, true);
        }

        // Global quorum: receivedVotes * 100 >= expectedVotes * 80
        globalQuorumReached = (receivedVotes * 100 >= expectedVotes * 80);
        if (!globalQuorumReached) {
            return (false, receivedVotes, expectedVotes, false, false, false);
        }

        uint256 activeCount = roundActiveCount[roundId];
        uint256 votersPerCandidate = activeCount - 1;
        uint256 majority = (votersPerCandidate / 2) + 1;

        bool allDecidable;
        (candidateQuorumsReached, allDecidable) = _checkCandidateQuorums(roundId, votersPerCandidate, majority);

        canFinalize = globalQuorumReached && candidateQuorumsReached && allDecidable;
        return (canFinalize, receivedVotes, expectedVotes, false, globalQuorumReached, candidateQuorumsReached);
    }

    // 5. Finalize Voting (Aggregator) -> VOTING_FINALIZED
    // Evaluates consensus strictly using snapshotted activeInRound participants (full or quorum)
    function finalizeVoting(uint256 roundId) external onlyAggregator {
        require(roundPhase[roundId] == RoundPhase.VOTING, "Not voting phase");

        uint256 activeCount = roundActiveCount[roundId];
        uint256 expectedVotes = roundExpectedVoteCount[roundId];
        uint256 receivedVotes = roundVoteCount[roundId];

        // v2 (majorite relative, docker/agent/contracts.py) : moins de 2 votants eligibles par candidat
        // (moins de 3 actifs) -> aucune decision (ABSTAIN), confiance inchangee, le round peut se terminer.
        if (activeCount < MIN_ACTIVE_FOR_DECISION) {
            for (uint256 i = 0; i < agentAddresses.length; i++) {
                address candidate = agentAddresses[i];
                if (!activeInRound[roundId][candidate]) continue;
                roundDecision[roundId][candidate] = VoteDecision.ABSTAIN;
                emit ConsensusResult(roundId, candidate, VoteDecision.ABSTAIN);
            }
            roundPhase[roundId] = RoundPhase.VOTING_FINALIZED;
            emit VotingFinalized(roundId, receivedVotes, false);
            return;
        }

        bool isFull = (receivedVotes == expectedVotes && expectedVotes > 0);
        bool isQuorum = false;

        uint256 votersPerCandidate = activeCount - 1;
        uint256 majority = (votersPerCandidate / 2) + 1;

        if (!isFull) {
            require(expectedVotes > 0 && receivedVotes * 100 >= expectedVotes * 80, "Global quorum not reached");
            (bool qOk, bool dOk) = _checkCandidateQuorums(roundId, votersPerCandidate, majority);
            require(qOk, "Candidate quorum not reached");
            require(dOk, "Candidate outcome ambiguous");
            isQuorum = true;
        }

        // ON-CHAIN consensus and trust score update
        for (uint256 i = 0; i < agentAddresses.length; i++) {
            address candidate = agentAddresses[i];
            if (!activeInRound[roundId][candidate]) continue;

            (uint256 acceptCount, uint256 rejectCount, ) = _countCandidateVotes(roundId, candidate);
            _applyConsensusDecision(roundId, candidate, acceptCount, rejectCount, majority);
        }

        roundPhase[roundId] = RoundPhase.VOTING_FINALIZED;
        emit VotingFinalized(roundId, receivedVotes, isQuorum);
    }

    // 6. Register Global Model Hash (Aggregator) -> GLOBAL_MODEL_REGISTERED
    function registerGlobalModelHash(uint256 roundId, bytes32 globalModelHash, bytes32 merkleRoot)
        external onlyAggregator {
        require(roundPhase[roundId] == RoundPhase.VOTING_FINALIZED, "Voting not finalized");
        require(globalModelHash != bytes32(0), "Empty global model hash");

        roundGlobalModelHash[roundId] = globalModelHash;
        roundMerkleRoot[roundId] = merkleRoot;
        roundPhase[roundId] = RoundPhase.GLOBAL_MODEL_REGISTERED;
        emit GlobalModelRegistered(roundId, globalModelHash, merkleRoot);
    }

    // 7. Finalize Round (Aggregator) -> FINALIZED
    function finalizeRound(uint256 roundId) external onlyAggregator {
        require(
            roundPhase[roundId] == RoundPhase.GLOBAL_MODEL_REGISTERED,
            "Global model not registered"
        );
        roundPhase[roundId] = RoundPhase.FINALIZED;
        emit RoundFinalized(roundId);
    }

    // --- Additional View Functions ---
    function getTrust(address agent) external view returns (uint256) {
        return trustScores[agent];
    }

    function isExcluded(address agent) external view returns (bool) {
        return agents[agent].isExcluded;
    }

    function getVote(uint256 roundId, address voter, address candidate)
        external view returns (VoteDecision) {
        return votes[roundId][voter][candidate];
    }

    function getModelHash(uint256 roundId, address agent)
        external view returns (bytes32) {
        return modelHashes[roundId][agent];
    }

    function getRoundPhase(uint256 roundId) external view returns (RoundPhase) {
        return roundPhase[roundId];
    }

    function getRoundDecision(uint256 roundId, address agent)
        external view returns (VoteDecision) {
        return roundDecision[roundId][agent];
    }

    function isAcceptedForRound(uint256 roundId, address agent)
        external view returns (bool) {
        return roundDecision[roundId][agent] == VoteDecision.ACCEPT;
    }

    function getAgents() external view returns (address[] memory) {
        return agentAddresses;
    }
}
