// SPDX-License-Identifier: MIT
pragma solidity ^0.8.28;

contract TradeFinanceRegistry {

    address public owner;

    // Invoice statuses
    enum Status {
        VERIFIED,
        FINANCED,
        REPAID,
        CANCELLED
    }

    // Invoice information
    struct Invoice {
        bytes32 invoiceHash;
        address registeredBy;
        address financedBy;
        Status status;
    }

    // Store invoice records
    mapping(string => Invoice) private invoices;

    // Check whether invoice exists
    mapping(string => bool) public invoiceExists;

    // Prevent duplicate invoice fingerprints
    mapping(bytes32 => bool) public usedHashes;

    // Authorized banks
    mapping(address => bool) public authorizedBanks;

    // Blockchain events
    event BankAuthorized(address bank);
    event BankRevoked(address bank);
    event InvoiceCancelled(string invoiceId, address bank, string reason);

    event InvoiceRegistered(
        string invoiceId,
        bytes32 invoiceHash,
        address bank
    );

    event InvoiceFinanced(
        string invoiceId,
        address bank
    );

    event InvoiceRepaid(
        string invoiceId,
        address bank
    );


    // Runs when contract is deployed
    constructor() {
        owner = msg.sender;
    }


    // Only owner can execute
    modifier onlyOwner() {
        require(msg.sender == owner, "Only owner allowed");
        _;
    }


    // Only authorized banks can execute
    modifier onlyBank() {
        require(authorizedBanks[msg.sender], "Bank not authorized");
        _;
    }


    // 1. Authorize a bank
    function authorizeBank(address bank)
        public
        onlyOwner
    {
        require(bank != address(0), "Invalid bank");

        authorizedBanks[bank] = true;

        emit BankAuthorized(bank);
    }


    // Remove a bank's permission to register, finance or cancel
    function revokeBank(address bank)
        public
        onlyOwner
    {
        require(authorizedBanks[bank], "Bank not authorized");

        authorizedBanks[bank] = false;

        emit BankRevoked(bank);
    }


    // 2. Register a verified invoice
    function registerInvoice(
        string memory invoiceId,
        bytes32 invoiceHash
    )
        public
        onlyBank
    {
        require(bytes(invoiceId).length > 0, "Empty invoice ID");

        require(
            !invoiceExists[invoiceId] ||
                invoices[invoiceId].status == Status.CANCELLED,
            "Invoice already exists"
        );

        require(invoiceHash != bytes32(0), "Invalid hash");

        require(!usedHashes[invoiceHash], "Duplicate invoice");

        invoices[invoiceId] = Invoice({
            invoiceHash: invoiceHash,
            registeredBy: msg.sender,
            financedBy: address(0),
            status: Status.VERIFIED
        });

        invoiceExists[invoiceId] = true;
        usedHashes[invoiceHash] = true;

        emit InvoiceRegistered(
            invoiceId,
            invoiceHash,
            msg.sender
        );
    }


    // 3. Finance a verified invoice
    function financeInvoice(string memory invoiceId)
        public
        onlyBank
    {
        require(invoiceExists[invoiceId], "Invoice does not exist");

        require(
            invoices[invoiceId].status == Status.VERIFIED,
            "Invoice not available"
        );

        invoices[invoiceId].status = Status.FINANCED;

        invoices[invoiceId].financedBy = msg.sender;

        emit InvoiceFinanced(invoiceId, msg.sender);
    }


    // 4. Mark invoice as repaid
    function markRepaid(string memory invoiceId)
        public
    {
        require(invoiceExists[invoiceId], "Invoice does not exist");

        require(
            invoices[invoiceId].status == Status.FINANCED,
            "Invoice not financed"
        );

        require(
            invoices[invoiceId].financedBy == msg.sender,
            "Only financing bank allowed"
        );

        invoices[invoiceId].status = Status.REPAID;

        emit InvoiceRepaid(invoiceId, msg.sender);
    }


    // Cancel a wrong entry. History stays on chain; the hash can be reused.
    function cancelInvoice(string memory invoiceId, string memory reason)
        public
        onlyBank
    {
        require(invoiceExists[invoiceId], "Invoice does not exist");

        Invoice storage inv = invoices[invoiceId];

        require(inv.status == Status.VERIFIED, "Only unfinanced invoices");

        require(inv.registeredBy == msg.sender, "Only registering bank allowed");

        inv.status = Status.CANCELLED;

        usedHashes[inv.invoiceHash] = false;

        emit InvoiceCancelled(invoiceId, msg.sender, reason);
    }


    // 5. Check invoice status
    function checkInvoice(string memory invoiceId)
        public
        view
        returns (bool exists, Status status)
    {
        return (
            invoiceExists[invoiceId],
            invoices[invoiceId].status
        );
    }


    // 6. Retrieve complete invoice information
    function getInvoice(string memory invoiceId)
        public
        view
        returns (
            bytes32 invoiceHash,
            address registeredBy,
            address financedBy,
            Status status
        )
    {
        require(invoiceExists[invoiceId], "Invoice does not exist");

        Invoice memory inv = invoices[invoiceId];

        return (
            inv.invoiceHash,
            inv.registeredBy,
            inv.financedBy,
            inv.status
        );
    }
}